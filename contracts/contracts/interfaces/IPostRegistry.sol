// SPDX-License-Identifier: MIT
pragma solidity ^0.8.28;

/// @title Інтерфейс реєстру дописів ToxGuard
interface IPostRegistry {
    /// @notice Стани допису. None означає, що допису не існує.
    enum PostState {
        None,
        Pending,
        Published,
        Hidden,
        UnderAppeal,
        Restored,
        HiddenFinal
    }

    /// @notice Запис про допис у ланцюгу. Текст зберігається поза ланцюгом.
    struct Post {
        address author;
        uint40 createdAt;
        uint40 hiddenAt;
        PostState state;
        bytes32 contentHash;
    }

    /// @notice Повертає допис за ідентифікатором.
    function getPost(uint256 postId) external view returns (Post memory);

    /// @notice Переводить допис у новий стан, якщо перехід дозволено.
    function setState(uint256 postId, PostState to) external;

    /// @notice Змінює репутацію автора.
    function adjustReputation(address account, int64 delta) external;

    /// @notice Репутація адреси.
    function reputation(address account) external view returns (int64);

    /// @notice Останній момент, коли можна подати апеляцію на прихований допис.
    function appealDeadline(uint256 postId) external view returns (uint256);
}
