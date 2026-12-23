// SPDX-License-Identifier: MIT
pragma solidity ^0.8.28;

import {IPostRegistry} from "../interfaces/IPostRegistry.sol";

/// @title Неоптимізований submitDecision для порівняння газу
/// @notice Та сама логіка, що й у ModerationEngine, але рішення займає 7 слотів замість 3:
/// числа uint256, мітки масивом bool[6], статистика моделі в окремих mapping.
contract NaiveModerationEngine {
    struct Decision {
        bytes32 modelId;
        bytes32 inputHash;
        uint256 scoreBps;
        bool[6] labels;
        bool toxic;
        bool overturned;
        uint256 decidedAt;
        address oracle;
    }

    IPostRegistry public immutable registry;
    address public oracle;
    mapping(bytes32 => uint256) public threshold;
    mapping(bytes32 => bool) public active;
    mapping(bytes32 => uint256) public decisionsCount;
    mapping(bytes32 => uint256) public hiddenCount;
    mapping(uint256 => Decision) public decisions;

    event DecisionRecorded(uint256 indexed postId, bytes32 indexed modelId, bytes32 inputHash, uint256 scoreBps, bool toxic);

    constructor(IPostRegistry postRegistry, address oracleAddress) {
        registry = postRegistry;
        oracle = oracleAddress;
    }

    /// @notice Реєструє модель.
    function registerModel(bytes32 modelId, uint256 thresholdBps) external {
        threshold[modelId] = thresholdBps;
        active[modelId] = true;
    }

    /// @notice Записує рішення моделі.
    function submitDecision(uint256 postId, bytes32 modelId, bytes32 inputHash, uint256 scoreBps, bool[6] calldata labels)
        external
    {
        require(msg.sender == oracle, "ModerationEngine: caller is not the oracle");
        require(active[modelId], "ModerationEngine: unknown model");
        require(scoreBps <= 10000, "ModerationEngine: score out of range");
        IPostRegistry.Post memory p = registry.getPost(postId);
        require(p.state == IPostRegistry.PostState.Pending, "ModerationEngine: post is not pending");
        require(p.contentHash == inputHash, "ModerationEngine: input hash mismatch");
        bool toxic = scoreBps >= threshold[modelId];
        decisions[postId] = Decision(modelId, inputHash, scoreBps, labels, toxic, false, block.timestamp, msg.sender);
        decisionsCount[modelId] += 1;
        if (toxic) hiddenCount[modelId] += 1;
        emit DecisionRecorded(postId, modelId, inputHash, scoreBps, toxic);
        registry.setState(postId, toxic ? IPostRegistry.PostState.Hidden : IPostRegistry.PostState.Published);
    }
}
