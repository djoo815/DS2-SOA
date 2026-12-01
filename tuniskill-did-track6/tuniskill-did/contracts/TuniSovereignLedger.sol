// SPDX-License-Identifier: MIT
pragma solidity ^0.8.20;

/// TuniSkill-DID (Track 6): anchors salted commitments of W3C Verifiable Credentials.
/// Only the commitment hash, the university name and the public score/threshold are stored:
/// the student's identity (DID, name) never touches the chain.
contract TuniSovereignLedger {
    struct VerifiedSettlement {
        bytes32 zkCommitmentHash;
        string university;
        string agentThreadId;
        uint256 achievedScore;
        uint256 minThreshold;
        uint256 timestamp;
        address verifierAgent;
    }

    mapping(bytes32 => VerifiedSettlement) public settlements;
    bytes32[] public settlementHashes;

    event SettlementAnchored(
        bytes32 indexed zkCommitmentHash,
        string university,
        string agentThreadId,
        uint256 achievedScore,
        uint256 timestamp
    );

    function anchorZKSettlement(
        bytes32 _zkCommitmentHash,
        string calldata _university,
        string calldata _agentThreadId,
        uint256 _achievedScore,
        uint256 _minThreshold
    ) external {
        require(_achievedScore >= _minThreshold, "Score below competency threshold");
        require(settlements[_zkCommitmentHash].timestamp == 0, "Commitment already anchored");

        settlements[_zkCommitmentHash] = VerifiedSettlement({
            zkCommitmentHash: _zkCommitmentHash,
            university: _university,
            agentThreadId: _agentThreadId,
            achievedScore: _achievedScore,
            minThreshold: _minThreshold,
            timestamp: block.timestamp,
            verifierAgent: msg.sender
        });
        settlementHashes.push(_zkCommitmentHash);
        emit SettlementAnchored(_zkCommitmentHash, _university, _agentThreadId, _achievedScore, block.timestamp);
    }
}
