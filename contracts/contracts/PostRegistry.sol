// SPDX-License-Identifier: MIT
pragma solidity ^0.8.28;

import {AccessControl} from "@openzeppelin/contracts/access/AccessControl.sol";
import {Pausable} from "@openzeppelin/contracts/utils/Pausable.sol";
import {IPostRegistry} from "./interfaces/IPostRegistry.sol";

/// @title Реєстр дописів і репутації авторів
/// @notice Зберігає лише хеш тексту з сіллю, автора і стан допису. Сам текст лежить у позаланцюговому сховищі.
/// @dev Стан допису є скінченним автоматом. Змінювати його можуть лише контракти з MODERATOR_ROLE
/// і будь-хто через finalizeExpired після закінчення строку апеляції.
contract PostRegistry is IPostRegistry, AccessControl, Pausable {
    bytes32 public constant MODERATOR_ROLE = keccak256("MODERATOR_ROLE");
    bytes32 public constant PAUSER_ROLE = keccak256("PAUSER_ROLE");

    /// @notice Скільки часу автор має на апеляцію після приховування.
    uint256 public constant APPEAL_WINDOW = 7 days;

    uint256 public postCount;
    mapping(uint256 => Post) private _posts;
    mapping(address => uint256[]) private _postsByAuthor;
    mapping(address => int64) public reputation;

    event PostCreated(uint256 indexed postId, address indexed author, bytes32 contentHash, bytes32 storageRef);
    event PostStateChanged(uint256 indexed postId, PostState from, PostState to);
    event ReputationChanged(address indexed account, int64 delta, int64 newValue);

    error EmptyHash();
    error UnknownPost(uint256 postId);
    error BadTransition(PostState from, PostState to);
    error AppealWindowOpen(uint256 deadline);
    error NotHidden(PostState state);

    /// @param admin адреса адміністратора (мультипідпис у реальному розгортанні)
    constructor(address admin) {
        _grantRole(DEFAULT_ADMIN_ROLE, admin);
        _grantRole(PAUSER_ROLE, admin);
    }

    /// @notice Створює допис у стані Pending.
    /// @param contentHash keccak256(сіль || текст), обчислений сервером збереження
    /// @param storageRef ідентифікатор запису в позаланцюговому сховищі, зберігається лише в події
    /// @return postId ідентифікатор нового допису
    function createPost(bytes32 contentHash, bytes32 storageRef) external whenNotPaused returns (uint256 postId) {
        if (contentHash == bytes32(0)) revert EmptyHash();
        postId = ++postCount;
        _posts[postId] = Post({
            author: msg.sender,
            createdAt: uint40(block.timestamp),
            hiddenAt: 0,
            state: PostState.Pending,
            contentHash: contentHash
        });
        _postsByAuthor[msg.sender].push(postId);
        emit PostCreated(postId, msg.sender, contentHash, storageRef);
        emit PostStateChanged(postId, PostState.None, PostState.Pending);
    }

    /// @inheritdoc IPostRegistry
    function setState(uint256 postId, PostState to) external onlyRole(MODERATOR_ROLE) {
        _setState(postId, to);
    }

    /// @notice Остаточно приховує допис, на який автор не подав апеляцію вчасно. Викликати може будь-хто.
    /// @param postId ідентифікатор допису в стані Hidden
    function finalizeExpired(uint256 postId) external {
        uint256 deadline = appealDeadline(postId);
        if (block.timestamp <= deadline) revert AppealWindowOpen(deadline);
        _setState(postId, PostState.HiddenFinal);
    }

    /// @inheritdoc IPostRegistry
    function adjustReputation(address account, int64 delta) external onlyRole(MODERATOR_ROLE) {
        int64 value = reputation[account] + delta;
        reputation[account] = value;
        emit ReputationChanged(account, delta, value);
    }

    /// @notice Зупиняє створення дописів.
    function pause() external onlyRole(PAUSER_ROLE) {
        _pause();
    }

    /// @notice Знімає зупинку.
    function unpause() external onlyRole(PAUSER_ROLE) {
        _unpause();
    }

    /// @inheritdoc IPostRegistry
    function getPost(uint256 postId) external view returns (Post memory) {
        Post memory p = _posts[postId];
        if (p.state == PostState.None) revert UnknownPost(postId);
        return p;
    }

    /// @inheritdoc IPostRegistry
    function appealDeadline(uint256 postId) public view returns (uint256) {
        Post storage p = _posts[postId];
        if (p.state != PostState.Hidden) revert NotHidden(p.state);
        return uint256(p.hiddenAt) + APPEAL_WINDOW;
    }

    /// @notice Перевіряє, що текст і сіль з позаланцюгового сховища відповідають хешу в ланцюгу.
    /// @param postId ідентифікатор допису
    /// @param salt сіль, видана сервером при збереженні
    /// @param text текст допису у UTF-8
    /// @return true, якщо текст не підмінено
    function verifyContent(uint256 postId, bytes32 salt, string calldata text) external view returns (bool) {
        return _posts[postId].contentHash == keccak256(abi.encodePacked(salt, text));
    }

    /// @notice Кількість дописів автора.
    function postCountOf(address author) external view returns (uint256) {
        return _postsByAuthor[author].length;
    }

    /// @notice Сторінка ідентифікаторів дописів автора, щоб не повертати необмежений масив.
    /// @param author адреса автора
    /// @param offset скільки пропустити
    /// @param limit скільки повернути максимум
    function getPostsByAuthor(address author, uint256 offset, uint256 limit) external view returns (uint256[] memory ids) {
        uint256[] storage all = _postsByAuthor[author];
        if (offset >= all.length) return new uint256[](0);
        uint256 end = offset + limit;
        if (end > all.length) end = all.length;
        ids = new uint256[](end - offset);
        for (uint256 i = offset; i < end; ++i) {
            ids[i - offset] = all[i];
        }
    }

    /// @notice Чи дозволений перехід між станами.
    function isAllowed(PostState from, PostState to) public pure returns (bool) {
        if (from == PostState.Pending) return to == PostState.Published || to == PostState.Hidden;
        if (from == PostState.Hidden) return to == PostState.UnderAppeal || to == PostState.HiddenFinal;
        if (from == PostState.UnderAppeal) return to == PostState.Restored || to == PostState.HiddenFinal;
        return false;
    }

    function _setState(uint256 postId, PostState to) private {
        Post storage p = _posts[postId];
        PostState from = p.state;
        if (from == PostState.None) revert UnknownPost(postId);
        if (!isAllowed(from, to)) revert BadTransition(from, to);
        p.state = to;
        if (to == PostState.Hidden) p.hiddenAt = uint40(block.timestamp);
        emit PostStateChanged(postId, from, to);
    }
}
