// SPDX-License-Identifier: MIT
pragma solidity ^0.8.28;

import {AccessControl} from "@openzeppelin/contracts/access/AccessControl.sol";
import {Pausable} from "@openzeppelin/contracts/utils/Pausable.sol";
import {EIP712} from "@openzeppelin/contracts/utils/cryptography/EIP712.sol";
import {ECDSA} from "@openzeppelin/contracts/utils/cryptography/ECDSA.sol";
import {IPostRegistry} from "./interfaces/IPostRegistry.sol";
import {IModerationEngine} from "./interfaces/IModerationEngine.sol";

/// @title Журнал рішень ML-моделі і реєстр моделей
/// @notice Оракул записує ймовірність токсичності, маску міток, ідентифікатор моделі і хеш входу.
/// Рішення «приховати» ухвалює контракт за порогом зареєстрованої моделі, а не оракул.
/// @dev Рішення приймається двома способами: транзакцією оракула (push) або підписом оракула EIP-712,
/// який може подати будь-хто.
contract ModerationEngine is IModerationEngine, AccessControl, Pausable, EIP712 {
    bytes32 public constant ORACLE_ROLE = keccak256("ORACLE_ROLE");
    bytes32 public constant APPEALS_ROLE = keccak256("APPEALS_ROLE");
    bytes32 public constant PAUSER_ROLE = keccak256("PAUSER_ROLE");

    bytes32 public constant DECISION_TYPEHASH = keccak256(
        "Decision(uint256 postId,bytes32 modelId,bytes32 inputHash,uint16 scoreBps,uint8 labels,uint256 deadline)"
    );

    uint16 public constant MAX_BPS = 10_000;
    uint8 public constant LABEL_MASK = 0x3f;

    /// @notice Зареєстрована модель і її статистика для аудиту.
    struct Model {
        uint16 thresholdBps;
        bool active;
        uint32 decisions;
        uint32 hidden;
        uint32 overturned;
        uint40 registeredAt;
    }

    /// @notice Рішення моделі щодо одного допису.
    struct Decision {
        bytes32 modelId;
        bytes32 inputHash;
        uint16 scoreBps;
        uint8 labels;
        bool toxic;
        bool overturned;
        uint40 decidedAt;
        address oracle;
    }

    IPostRegistry public immutable registry;

    mapping(bytes32 => Model) public models;
    mapping(bytes32 => string) public modelCards;
    mapping(uint256 => Decision) private _decisions;

    event ModelRegistered(bytes32 indexed modelId, uint16 thresholdBps, string cardRef);
    event ModelDeactivated(bytes32 indexed modelId);
    event DecisionRecorded(
        uint256 indexed postId,
        bytes32 indexed modelId,
        bytes32 inputHash,
        uint16 scoreBps,
        uint8 labels,
        bool toxic,
        address indexed oracle
    );
    event DecisionOverturned(uint256 indexed postId, bytes32 indexed modelId);
    event OracleReplaced(address indexed oldOracle, address indexed newOracle);

    error ZeroAddress();
    error ModelExists(bytes32 modelId);
    error UnknownModel(bytes32 modelId);
    error BadThreshold(uint16 thresholdBps);
    error BadScore(uint16 scoreBps);
    error BadLabels(uint8 labels);
    error NotPending(uint256 postId);
    error HashMismatch(bytes32 expected, bytes32 actual);
    error NoDecision(uint256 postId);
    error AlreadyOverturned(uint256 postId);
    error NotOracle(address signer);
    error SignatureExpired(uint256 deadline);

    /// @param admin адміністратор (реєструє моделі, змінює оракула)
    /// @param oracle початкова адреса оракула
    /// @param postRegistry адреса реєстру дописів
    constructor(address admin, address oracle, IPostRegistry postRegistry) EIP712("ToxGuard", "1") {
        if (admin == address(0) || oracle == address(0) || address(postRegistry) == address(0)) revert ZeroAddress();
        registry = postRegistry;
        _grantRole(DEFAULT_ADMIN_ROLE, admin);
        _grantRole(PAUSER_ROLE, admin);
        _grantRole(ORACLE_ROLE, oracle);
    }

    /// @notice Реєструє нову версію моделі.
    /// @param modelId sha256 файлу моделі
    /// @param thresholdBps поріг ймовірності в базисних пунктах, з якого допис приховується
    /// @param cardRef посилання на model card (CID в IPFS або URL)
    function registerModel(bytes32 modelId, uint16 thresholdBps, string calldata cardRef)
        external
        onlyRole(DEFAULT_ADMIN_ROLE)
    {
        if (models[modelId].registeredAt != 0) revert ModelExists(modelId);
        if (thresholdBps == 0 || thresholdBps >= MAX_BPS) revert BadThreshold(thresholdBps);
        models[modelId] = Model({
            thresholdBps: thresholdBps,
            active: true,
            decisions: 0,
            hidden: 0,
            overturned: 0,
            registeredAt: uint40(block.timestamp)
        });
        modelCards[modelId] = cardRef;
        emit ModelRegistered(modelId, thresholdBps, cardRef);
    }

    /// @notice Вимикає модель: нові рішення від неї не приймаються, статистика лишається.
    function deactivateModel(bytes32 modelId) external onlyRole(DEFAULT_ADMIN_ROLE) {
        if (!models[modelId].active) revert UnknownModel(modelId);
        models[modelId].active = false;
        emit ModelDeactivated(modelId);
    }

    /// @notice Записує рішення моделі щодо допису. Викликає лише оракул.
    /// @param postId допис у стані Pending
    /// @param modelId ідентифікатор зареєстрованої активної моделі
    /// @param inputHash хеш тексту, який оцінила модель; має збігатися з хешем допису
    /// @param scoreBps ймовірність токсичності, 0..10000
    /// @param labels маска шести міток Jigsaw (toxic = біт 0 ... identity_hate = біт 5)
    function submitDecision(uint256 postId, bytes32 modelId, bytes32 inputHash, uint16 scoreBps, uint8 labels)
        external
        onlyRole(ORACLE_ROLE)
        whenNotPaused
    {
        _record(postId, modelId, inputHash, scoreBps, labels, msg.sender);
    }

    /// @notice Записує рішення, підписане оракулом за EIP-712. Подати транзакцію може будь-хто.
    /// @dev Повторно використати підпис неможливо: після першого запису допис уже не в стані Pending.
    /// @param deadline час, після якого підпис недійсний
    /// @param signature підпис оракула над структурою Decision
    function submitDecisionBySig(
        uint256 postId,
        bytes32 modelId,
        bytes32 inputHash,
        uint16 scoreBps,
        uint8 labels,
        uint256 deadline,
        bytes calldata signature
    ) external whenNotPaused {
        if (block.timestamp > deadline) revert SignatureExpired(deadline);
        bytes32 structHash =
            keccak256(abi.encode(DECISION_TYPEHASH, postId, modelId, inputHash, scoreBps, labels, deadline));
        address signer = ECDSA.recover(_hashTypedDataV4(structHash), signature);
        if (!hasRole(ORACLE_ROLE, signer)) revert NotOracle(signer);
        _record(postId, modelId, inputHash, scoreBps, labels, signer);
    }

    /// @inheritdoc IModerationEngine
    function markOverturned(uint256 postId) external onlyRole(APPEALS_ROLE) {
        Decision storage d = _decisions[postId];
        if (d.decidedAt == 0) revert NoDecision(postId);
        if (d.overturned) revert AlreadyOverturned(postId);
        d.overturned = true;
        models[d.modelId].overturned += 1;
        emit DecisionOverturned(postId, d.modelId);
    }

    /// @notice Замінює адресу оракула одним викликом: стара втрачає роль, нова отримує.
    /// @param oldOracle поточна адреса (може бути скомпрометована)
    /// @param newOracle нова адреса
    function setOracle(address oldOracle, address newOracle) external onlyRole(DEFAULT_ADMIN_ROLE) {
        if (newOracle == address(0)) revert ZeroAddress();
        if (!hasRole(ORACLE_ROLE, oldOracle)) revert NotOracle(oldOracle);
        _revokeRole(ORACLE_ROLE, oldOracle);
        _grantRole(ORACLE_ROLE, newOracle);
        emit OracleReplaced(oldOracle, newOracle);
    }

    /// @notice Аварійна зупинка прийому рішень.
    function pause() external onlyRole(PAUSER_ROLE) {
        _pause();
    }

    /// @notice Знімає аварійну зупинку.
    function unpause() external onlyRole(PAUSER_ROLE) {
        _unpause();
    }

    /// @notice Рішення щодо допису.
    function getDecision(uint256 postId) external view returns (Decision memory) {
        Decision memory d = _decisions[postId];
        if (d.decidedAt == 0) revert NoDecision(postId);
        return d;
    }

    /// @notice Статистика моделі для аудиту.
    /// @return decisions усього рішень
    /// @return hidden скільки дописів приховано
    /// @return overturned скільки приховувань скасовано журі
    function modelStats(bytes32 modelId) external view returns (uint32 decisions, uint32 hidden, uint32 overturned) {
        Model storage m = models[modelId];
        return (m.decisions, m.hidden, m.overturned);
    }

    /// @notice Домен EIP-712 для оракула, що підписує рішення поза ланцюгом.
    function domainSeparator() external view returns (bytes32) {
        return _domainSeparatorV4();
    }

    function _record(
        uint256 postId,
        bytes32 modelId,
        bytes32 inputHash,
        uint16 scoreBps,
        uint8 labels,
        address oracle
    ) private {
        Model storage m = models[modelId];
        if (!m.active) revert UnknownModel(modelId);
        if (scoreBps > MAX_BPS) revert BadScore(scoreBps);
        if (labels & ~LABEL_MASK != 0) revert BadLabels(labels);
        IPostRegistry.Post memory p = registry.getPost(postId);
        if (p.state != IPostRegistry.PostState.Pending) revert NotPending(postId);
        if (p.contentHash != inputHash) revert HashMismatch(p.contentHash, inputHash);

        bool toxic = scoreBps >= m.thresholdBps;
        _decisions[postId] = Decision({
            modelId: modelId,
            inputHash: inputHash,
            scoreBps: scoreBps,
            labels: labels,
            toxic: toxic,
            overturned: false,
            decidedAt: uint40(block.timestamp),
            oracle: oracle
        });
        m.decisions += 1;
        if (toxic) m.hidden += 1;
        emit DecisionRecorded(postId, modelId, inputHash, scoreBps, labels, toxic, oracle);

        registry.setState(postId, toxic ? IPostRegistry.PostState.Hidden : IPostRegistry.PostState.Published);
    }
}
