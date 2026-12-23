// SPDX-License-Identifier: MIT
pragma solidity ^0.8.28;

/// @title Альтернатива для експерименту ЛР4: текст допису зберігається в сховищі контракту
/// @notice Показує, як газ росте з довжиною тексту, якщо не винести текст за межі ланцюга.
contract OnChainTextRegistry {
    struct Post {
        address author;
        uint64 createdAt;
        string text;
    }

    mapping(uint256 => Post) public posts;
    uint256 public postCount;

    event PostCreated(uint256 indexed postId, address indexed author);

    function createPost(string calldata text) external returns (uint256 postId) {
        postId = ++postCount;
        posts[postId] = Post(msg.sender, uint64(block.timestamp), text);
        emit PostCreated(postId, msg.sender);
    }
}
