// SPDX-License-Identifier: MIT
pragma solidity ^0.8.28;

interface ICourt {
    function joinJury() external payable;
    function leaveJury() external;
    function withdraw() external;
}

/// @notice Присяжний-контракт, що не приймає ETH. Для тесту помилки TransferFailed.
contract RejectEther {
    function join(ICourt court) external payable {
        court.joinJury{value: msg.value}();
    }

    function leaveAndWithdraw(ICourt court) external {
        court.leaveJury();
        court.withdraw();
    }
}
