// SPDX-License-Identifier: MIT
pragma solidity ^0.8.28;

/// @title Неоптимізований createPost для порівняння газу
/// @notice Та сама логіка, що й у PostRegistry, але поля структури не упаковані,
/// посилання на сховище зберігається рядком у сховищі контракту, перевірки через require з рядками.
contract NaivePostRegistry {
    struct Post {
        address author;
        uint256 createdAt;
        uint256 hiddenAt;
        uint8 state;
        bytes32 contentHash;
        string storageRef;
    }

    uint256 public postCount;
    mapping(uint256 => Post) public posts;
    mapping(address => uint256[]) public postsByAuthor;

    event PostCreated(uint256 indexed postId, address indexed author, bytes32 contentHash, string storageRef);
    event PostStateChanged(uint256 indexed postId, uint8 from, uint8 to);

    /// @notice Створює допис.
    function createPost(bytes32 contentHash, string calldata storageRef) external returns (uint256 postId) {
        require(contentHash != bytes32(0), "PostRegistry: empty content hash");
        postId = ++postCount;
        posts[postId] = Post(msg.sender, block.timestamp, 0, 1, contentHash, storageRef);
        postsByAuthor[msg.sender].push(postId);
        emit PostCreated(postId, msg.sender, contentHash, storageRef);
        emit PostStateChanged(postId, 0, 1);
    }
}
