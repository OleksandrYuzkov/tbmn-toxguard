// SPDX-License-Identifier: MIT
pragma solidity ^0.8.28;

import {AccessControl} from "@openzeppelin/contracts/access/AccessControl.sol";
import {Pausable} from "@openzeppelin/contracts/utils/Pausable.sol";
import {ReentrancyGuard} from "@openzeppelin/contracts/utils/ReentrancyGuard.sol";
import {IPostRegistry} from "./interfaces/IPostRegistry.sol";
import {IModerationEngine} from "./interfaces/IModerationEngine.sol";

/// @title Апеляції на рішення моделі із заставою і журі
/// @notice Автор прихованого допису вносить заставу, присяжні голосують у дві фази (commit-reveal).
/// Якщо більшість за автора, допис відновлюється, застава повертається, а рішення моделі позначається помилковим.
/// @dev Усі виплати нараховуються в credit і забираються через withdraw (pull-виплати).
/// Кількість присяжних на справу обмежена maxJurors, тому цикли в resolve мають сталу верхню межу.
/// Склад журі обирається жеребом з пулу присяжних у момент відкриття апеляції, а не тими, хто прийшов першим.
contract AppealCourt is AccessControl, Pausable, ReentrancyGuard {
    bytes32 public constant PAUSER_ROLE = keccak256("PAUSER_ROLE");
    uint16 public constant SLASH_BPS = 1_000;
    uint8 public constant MAX_ROUNDS = 3;

    enum AppealState {
        None,
        Open,
        Restored,
        Upheld
    }

    struct Appeal {
        uint256 postId;
        address author;
        uint96 stake;
        uint40 commitEnd;
        uint40 revealEnd;
        uint8 restoreVotes;
        uint8 upholdVotes;
        AppealState state;
        uint8 round;
        uint96 carry;
        address[] jurors;
    }

    struct Juror {
        uint128 bond;
        uint32 activeCases;
        bool active;
    }

    struct Vote {
        bytes32 commitment;
        bool revealed;
        bool restore;
    }

    IPostRegistry public immutable registry;
    IModerationEngine public immutable engine;

    uint256 public immutable appealStake;
    uint256 public immutable jurorBond;
    uint256 public immutable commitPeriod;
    uint256 public immutable revealPeriod;
    uint8 public immutable maxJurors;
    uint8 public immutable quorum;
    int64 public immutable minReputation;

    address public feeRecipient;
    uint256 public appealCount;

    mapping(uint256 => Appeal) private _appeals;
    mapping(uint256 => uint256) public appealOfPost;
    mapping(uint256 => mapping(address => Vote)) private _votes;
    mapping(uint256 => mapping(address => bool)) private _selected;
    mapping(address => Juror) public jurors;
    mapping(address => uint256) public credit;

    address[] private _pool;
    mapping(address => uint256) private _poolIndex;

    event JurorJoined(address indexed juror, uint256 bond);
    event JurorLeft(address indexed juror, uint256 bond);
    event JurySelected(uint256 indexed appealId, address[] jurors);
    event JurorSlashed(uint256 indexed appealId, address indexed juror, uint256 amount);
    event AppealOpened(uint256 indexed appealId, uint256 indexed postId, address indexed author, uint256 stake, uint256 commitEnd, uint256 revealEnd);
    event VoteCommitted(uint256 indexed appealId, address indexed juror);
    event VoteRevealed(uint256 indexed appealId, address indexed juror, bool restore);
    event AppealRetried(uint256 indexed appealId, uint8 round, uint256 commitEnd, uint256 revealEnd);
    event AppealResolved(uint256 indexed appealId, uint256 indexed postId, bool restored, uint8 restoreVotes, uint8 upholdVotes);
    event Credited(address indexed account, uint256 amount);
    event Withdrawn(address indexed account, uint256 amount);
    event FeeRecipientChanged(address indexed recipient);

    error ZeroAddress();
    error BadParams();
    error LowReputation(int64 reputation);
    error BondTooLow(uint256 bond, uint256 required);
    error JurorBusy(uint32 activeCases);
    error NotJuror(address account);
    error NotAuthor(address account);
    error AppealExists(uint256 appealId);
    error AppealWindowClosed(uint256 deadline);
    error StakeMismatch(uint256 sent, uint256 required);
    error UnknownAppeal(uint256 appealId);
    error AppealClosed(uint256 appealId);
    error WrongPhase();
    error AuthorCannotVote();
    error EmptyCommitment();
    error AlreadyCommitted();
    error NotSelected(address account);
    error NotEnoughJurors(uint256 available, uint8 quorum);
    error NotCommitted();
    error AlreadyRevealed();
    error BadReveal();
    error NothingToWithdraw();
    error TransferFailed();

    /// @notice Параметри апеляцій задаються при розгортанні і більше не змінюються.
    struct Params {
        uint256 appealStake;
        uint256 jurorBond;
        uint256 commitPeriod;
        uint256 revealPeriod;
        uint8 maxJurors;
        uint8 quorum;
        int64 minReputation;
    }

    /// @param admin адміністратор
    /// @param postRegistry реєстр дописів (контракт має отримати в ньому MODERATOR_ROLE)
    /// @param moderationEngine контракт модерації (контракт має отримати в ньому APPEALS_ROLE)
    /// @param params застави, тривалість фаз, розмір журі і кворум
    constructor(address admin, IPostRegistry postRegistry, IModerationEngine moderationEngine, Params memory params) {
        if (admin == address(0) || address(postRegistry) == address(0) || address(moderationEngine) == address(0)) {
            revert ZeroAddress();
        }
        if (
            params.appealStake == 0 || params.jurorBond == 0 || params.commitPeriod == 0 || params.revealPeriod == 0
                || params.quorum == 0 || params.maxJurors < params.quorum
        ) revert BadParams();
        registry = postRegistry;
        engine = moderationEngine;
        appealStake = params.appealStake;
        jurorBond = params.jurorBond;
        commitPeriod = params.commitPeriod;
        revealPeriod = params.revealPeriod;
        maxJurors = params.maxJurors;
        quorum = params.quorum;
        minReputation = params.minReputation;
        feeRecipient = admin;
        _grantRole(DEFAULT_ADMIN_ROLE, admin);
        _grantRole(PAUSER_ROLE, admin);
    }

    /// @notice Реєструє присяжного або поповнює його заставу.
    function joinJury() external payable whenNotPaused {
        int64 rep = registry.reputation(msg.sender);
        if (rep < minReputation) revert LowReputation(rep);
        Juror storage j = jurors[msg.sender];
        uint256 bond = uint256(j.bond) + msg.value;
        if (bond < jurorBond) revert BondTooLow(bond, jurorBond);
        j.bond = uint128(bond);
        j.active = true;
        _addToPool(msg.sender);
        emit JurorJoined(msg.sender, bond);
    }

    /// @notice Виходить з журі. Застава нараховується до виведення, якщо присяжний не бере участі у відкритих справах.
    function leaveJury() external {
        Juror storage j = jurors[msg.sender];
        if (!j.active) revert NotJuror(msg.sender);
        if (j.activeCases != 0) revert JurorBusy(j.activeCases);
        uint256 bond = j.bond;
        j.bond = 0;
        j.active = false;
        _removeFromPool(msg.sender);
        _credit(msg.sender, bond);
        emit JurorLeft(msg.sender, bond);
    }

    /// @notice Відкриває апеляцію на приховування допису. Застава має точно дорівнювати appealStake.
    /// @param postId допис автора в стані Hidden, строк апеляції не минув
    /// @return appealId ідентифікатор апеляції
    function openAppeal(uint256 postId) external payable whenNotPaused returns (uint256 appealId) {
        IPostRegistry.Post memory p = registry.getPost(postId);
        if (p.author != msg.sender) revert NotAuthor(msg.sender);
        if (appealOfPost[postId] != 0) revert AppealExists(appealOfPost[postId]);
        uint256 deadline = registry.appealDeadline(postId);
        if (block.timestamp > deadline) revert AppealWindowClosed(deadline);
        if (msg.value != appealStake) revert StakeMismatch(msg.value, appealStake);

        appealId = ++appealCount;
        Appeal storage a = _appeals[appealId];
        a.postId = postId;
        a.author = msg.sender;
        a.stake = uint96(msg.value);
        a.commitEnd = uint40(block.timestamp + commitPeriod);
        a.revealEnd = uint40(block.timestamp + commitPeriod + revealPeriod);
        a.state = AppealState.Open;
        appealOfPost[postId] = appealId;
        uint256 available = _available(a.author);
        if (available < quorum) revert NotEnoughJurors(available, quorum);
        _drawJury(appealId, a, available);

        emit AppealOpened(appealId, postId, msg.sender, msg.value, a.commitEnd, a.revealEnd);
        registry.setState(postId, IPostRegistry.PostState.UnderAppeal);
    }

    /// @notice Фаза 1: присяжний надсилає хеш голосу keccak256(abi.encode(appealId, round, restore, salt, juror)).
    /// @param appealId відкрита апеляція у фазі commit
    /// @param commitment хеш голосу
    function commitVote(uint256 appealId, bytes32 commitment) external {
        Appeal storage a = _openAppeal(appealId);
        if (block.timestamp >= a.commitEnd) revert WrongPhase();
        if (msg.sender == a.author) revert AuthorCannotVote();
        uint256 b = _ballot(appealId, a.round);
        if (!_selected[b][msg.sender]) revert NotSelected(msg.sender);
        if (commitment == bytes32(0)) revert EmptyCommitment();
        Vote storage v = _votes[b][msg.sender];
        if (v.commitment != bytes32(0)) revert AlreadyCommitted();

        v.commitment = commitment;
        emit VoteCommitted(appealId, msg.sender);
    }

    /// @notice Фаза 2: присяжний розкриває голос і сіль.
    /// @param restore true, якщо присяжний за відновлення допису
    /// @param salt сіль, використана при commit
    function revealVote(uint256 appealId, bool restore, bytes32 salt) external {
        Appeal storage a = _openAppeal(appealId);
        if (block.timestamp < a.commitEnd || block.timestamp >= a.revealEnd) revert WrongPhase();
        Vote storage v = _votes[_ballot(appealId, a.round)][msg.sender];
        if (v.commitment == bytes32(0)) revert NotCommitted();
        if (v.revealed) revert AlreadyRevealed();
        if (keccak256(abi.encode(appealId, a.round, restore, salt, msg.sender)) != v.commitment) revert BadReveal();

        v.revealed = true;
        v.restore = restore;
        if (restore) a.restoreVotes += 1;
        else a.upholdVotes += 1;
        emit VoteRevealed(appealId, msg.sender, restore);
    }

    /// @notice Завершує апеляцію після фази reveal. Викликати може будь-хто.
    /// @dev Якщо більшості немає (нічия або менше quorum розкритих голосів), тягнеться нове журі, всього до MAX_ROUNDS раундів;
    /// штрафи невдалого раунду переходять у наступний. Обрані присяжні, що не розкрили голос (або не проголосували), і голоси меншості штрафуються на SLASH_BPS застави присяжного.
    /// Штрафи (і застава автора, якщо він програв) діляться між присяжними більшості.
    function resolve(uint256 appealId) external {
        Appeal storage a = _openAppeal(appealId);
        if (block.timestamp < a.revealEnd) revert WrongPhase();

        uint8 r = a.restoreVotes;
        uint8 u = a.upholdVotes;
        bool hasMajority = r + u >= quorum && r != u;
        bool restored = hasMajority && r > u;
        uint256 b = _ballot(appealId, a.round);

        (uint256 pool, uint256 winners) = _slashJurors(b, a.jurors, hasMajority, restored);
        if (!hasMajority && a.round + 1 < MAX_ROUNDS) {
            uint256 available = _available(a.author);
            if (available >= quorum) {
                a.carry += uint96(pool);
                a.round += 1;
                a.restoreVotes = 0;
                a.upholdVotes = 0;
                a.commitEnd = uint40(block.timestamp + commitPeriod);
                a.revealEnd = uint40(block.timestamp + commitPeriod + revealPeriod);
                delete a.jurors;
                _drawJury(appealId, a, available);
                emit AppealRetried(appealId, a.round, a.commitEnd, a.revealEnd);
                return;
            }
        }
        pool += a.carry;
        a.carry = 0;
        a.state = restored ? AppealState.Restored : AppealState.Upheld;

        uint256 stake = a.stake;
        if (restored || !hasMajority) _credit(a.author, stake);
        else pool += stake;

        if (winners != 0) pool = _payWinners(b, a.jurors, restored, pool, winners);
        if (pool != 0) _credit(feeRecipient, pool);

        uint256 postId = a.postId;
        emit AppealResolved(appealId, postId, restored, r, u);
        if (restored) {
            registry.setState(postId, IPostRegistry.PostState.Restored);
            engine.markOverturned(postId);
            registry.adjustReputation(a.author, 1);
        } else {
            registry.setState(postId, IPostRegistry.PostState.HiddenFinal);
            if (hasMajority) registry.adjustReputation(a.author, -1);
        }
    }

    /// @notice Виводить усі нараховані кошти.
    function withdraw() external nonReentrant {
        uint256 amount = credit[msg.sender];
        if (amount == 0) revert NothingToWithdraw();
        credit[msg.sender] = 0;
        (bool ok,) = payable(msg.sender).call{value: amount}("");
        if (!ok) revert TransferFailed();
        emit Withdrawn(msg.sender, amount);
    }

    /// @notice Змінює отримувача залишків від поділу і штрафів без переможців.
    function setFeeRecipient(address recipient) external onlyRole(DEFAULT_ADMIN_ROLE) {
        if (recipient == address(0)) revert ZeroAddress();
        feeRecipient = recipient;
        emit FeeRecipientChanged(recipient);
    }

    /// @notice Аварійна зупинка: нові апеляції і нові присяжні не приймаються.
    /// @dev Голосування, завершення і виведення працюють і на паузі, щоб кошти користувачів не заблокувалися.
    function pause() external onlyRole(PAUSER_ROLE) {
        _pause();
    }

    /// @notice Знімає аварійну зупинку.
    function unpause() external onlyRole(PAUSER_ROLE) {
        _unpause();
    }

    /// @notice Дані апеляції без списку присяжних.
    function getAppeal(uint256 appealId)
        external
        view
        returns (
            uint256 postId,
            address author,
            uint256 stake,
            uint256 commitEnd,
            uint256 revealEnd,
            uint8 restoreVotes,
            uint8 upholdVotes,
            AppealState state
        )
    {
        Appeal storage a = _appeals[appealId];
        if (a.state == AppealState.None) revert UnknownAppeal(appealId);
        return (a.postId, a.author, a.stake, a.commitEnd, a.revealEnd, a.restoreVotes, a.upholdVotes, a.state);
    }

    /// @notice Кількість присяжних у пулі, з якого тягнеться жереб.
    function poolSize() external view returns (uint256) {
        return _pool.length;
    }

    /// @notice Чи обрано присяжного жеребом у поточний раунд справи.
    function selected(uint256 appealId, address juror) external view returns (bool) {
        return _selected[_ballot(appealId, _appeals[appealId].round)][juror];
    }

    /// @notice Штрафи невдалих раундів, що чекають на поділ після остаточного рішення.
    function carryOf(uint256 appealId) external view returns (uint256) {
        return _appeals[appealId].carry;
    }

    /// @notice Поточний раунд справи (0, 1 або 2).
    function roundOf(uint256 appealId) external view returns (uint8) {
        return _appeals[appealId].round;
    }

    /// @notice Присяжні, обрані жеребом у поточний раунд справи.
    function getJurors(uint256 appealId) external view returns (address[] memory) {
        return _appeals[appealId].jurors;
    }

    /// @notice Голос присяжного в поточному раунді справи.
    function getVote(uint256 appealId, address juror) external view returns (Vote memory) {
        return _votes[_ballot(appealId, _appeals[appealId].round)][juror];
    }

    /// @notice Хеш голосу для фази commit у поточному раунді. Зручно обчислювати поза ланцюгом тим самим способом.
    function commitmentOf(uint256 appealId, bool restore, bytes32 salt, address juror) external view returns (bytes32) {
        return keccak256(abi.encode(appealId, _appeals[appealId].round, restore, salt, juror));
    }

    function _openAppeal(uint256 appealId) private view returns (Appeal storage a) {
        a = _appeals[appealId];
        if (a.state == AppealState.None) revert UnknownAppeal(appealId);
        if (a.state != AppealState.Open) revert AppealClosed(appealId);
    }

    function _slashJurors(uint256 ballot, address[] storage list, bool hasMajority, bool restored)
        private
        returns (uint256 pool, uint256 winners)
    {
        uint256 slash = (jurorBond * SLASH_BPS) / 10_000;
        uint256 n = list.length;
        for (uint256 i; i < n; ++i) {
            address addr = list[i];
            Juror storage j = jurors[addr];
            j.activeCases -= 1;
            Vote storage v = _votes[ballot][addr];
            if (!v.revealed || (hasMajority && v.restore != restored)) {
                uint256 amount = slash < j.bond ? slash : j.bond;
                j.bond -= uint128(amount);
                if (j.bond < jurorBond) _removeFromPool(addr);
                pool += amount;
                emit JurorSlashed(ballot >> 8, addr, amount);
            } else if (hasMajority) {
                ++winners;
            }
        }
    }

    function _payWinners(uint256 ballot, address[] storage list, bool restored, uint256 pool, uint256 winners)
        private
        returns (uint256 rest)
    {
        uint256 share = pool / winners;
        uint256 n = list.length;
        for (uint256 i; i < n; ++i) {
            Vote storage v = _votes[ballot][list[i]];
            if (v.revealed && v.restore == restored) _credit(list[i], share);
        }
        rest = pool % winners;
    }

    /// @dev Жереб з block.prevrandao: до maxJurors різних присяжних з пулу, крім автора.
    /// Валідатор блоку теоретично може вплинути на prevrandao; для мережі з реальними коштами слід брати Chainlink VRF.
    function _drawJury(uint256 appealId, Appeal storage a, uint256 available) private {
        uint256 n = _pool.length;
        uint256 b = _ballot(appealId, a.round);
        uint256 k = available < maxJurors ? available : maxJurors;
        uint256 seed = uint256(keccak256(abi.encode(block.prevrandao, appealId, a.round, a.postId, a.author)));
        uint256 idx = seed % n;
        while (a.jurors.length < k) {
            address cand = _pool[idx];
            if (cand != a.author && !_selected[b][cand]) {
                _selected[b][cand] = true;
                a.jurors.push(cand);
                jurors[cand].activeCases += 1;
                seed = uint256(keccak256(abi.encode(seed)));
                idx = seed % n;
            } else {
                idx = (idx + 1) % n;
            }
        }
        emit JurySelected(appealId, a.jurors);
    }

    function _available(address author) private view returns (uint256) {
        return _poolIndex[author] != 0 ? _pool.length - 1 : _pool.length;
    }

    function _ballot(uint256 appealId, uint8 round) private pure returns (uint256) {
        return (appealId << 8) | round;
    }

    function _addToPool(address account) private {
        if (_poolIndex[account] != 0) return;
        _pool.push(account);
        _poolIndex[account] = _pool.length;
    }

    function _removeFromPool(address account) private {
        uint256 i = _poolIndex[account];
        if (i == 0) return;
        address last = _pool[_pool.length - 1];
        _pool[i - 1] = last;
        _poolIndex[last] = i;
        _pool.pop();
        delete _poolIndex[account];
    }

    function _credit(address account, uint256 amount) private {
        if (amount == 0) return;
        credit[account] += amount;
        emit Credited(account, amount);
    }
}
