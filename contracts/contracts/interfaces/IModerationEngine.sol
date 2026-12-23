// SPDX-License-Identifier: MIT
pragma solidity ^0.8.28;

/// @title Інтерфейс контракту модерації ToxGuard
interface IModerationEngine {
    /// @notice Позначає рішення моделі щодо допису як скасоване апеляцією.
    function markOverturned(uint256 postId) external;
}
