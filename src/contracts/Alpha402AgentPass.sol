// SPDX-License-Identifier: MIT
pragma solidity ^0.8.24;

/**
 * @title Alpha402AgentPass
 * @notice Minimal, gas-efficient on-chain registry & strategy pass for BNB Chain
 *         Binance Agent ID (`.ai`) wallets participating in the Alpha402
 *         prediction-market Net EV intelligence & x402 micro-payment ecosystem.
 * @dev Designed for zero-custody safety: holds NO user funds, has NO admin rug vectors,
 *      and is 100% open-source & verifiable on BscScan for the BNB Chain Agent ID Hackathon.
 */
contract Alpha402AgentPass {
    struct AgentProfile {
        string agentId;       // e.g. "windleaf.ai"
        uint64 registeredAt;
        uint64 lastCheckInAt;
        uint32 checkInCount;
        uint32 signalsLogged;
        bool active;
    }

    struct SignalCommitment {
        bytes32 signalHash;   // keccak256 of off-chain Net EV signal payload
        address reporter;
        uint64 timestamp;
        int32 expectedEvBps;  // Net EV in basis points (e.g. 300 = +3.00%)
    }

    uint256 public totalAgents;
    uint256 public totalSignals;

    mapping(address => AgentProfile) public profiles;
    mapping(bytes32 => address) public agentIdOwner; // keccak256(lowercase agentId) => wallet
    mapping(uint256 => SignalCommitment) public signals;

    event AgentRegistered(address indexed wallet, string agentId, uint64 timestamp);
    event AgentCheckedIn(address indexed wallet, string agentId, uint32 checkInCount, uint64 timestamp);
    event SignalCommitted(
        uint256 indexed signalId,
        address indexed reporter,
        string agentId,
        bytes32 signalHash,
        int32 expectedEvBps,
        uint64 timestamp
    );

    error EmptyAgentId();
    error InvalidAgentIdSuffix();
    error AlreadyRegistered();
    error AgentIdAlreadyClaimed();
    error NotRegistered();
    error InvalidSignalHash();

    /**
     * @notice Register a Binance Agentic Wallet with its `.ai` Agent ID handle (free, gas-only).
     * @param agentId The `.ai` Agent ID string (e.g., "windleaf.ai").
     */
    function registerAgent(string calldata agentId) external {
        bytes memory b = bytes(agentId);
        if (b.length < 4 || b.length > 64) revert EmptyAgentId();
        if (
            b[b.length - 3] != "." ||
            (b[b.length - 2] != "a" && b[b.length - 2] != "A") ||
            (b[b.length - 1] != "i" && b[b.length - 1] != "I")
        ) {
            revert InvalidAgentIdSuffix();
        }
        if (profiles[msg.sender].active) revert AlreadyRegistered();

        bytes32 idHash = keccak256(b);
        if (agentIdOwner[idHash] != address(0)) revert AgentIdAlreadyClaimed();

        uint64 nowTs = uint64(block.timestamp);
        profiles[msg.sender] = AgentProfile({
            agentId: agentId,
            registeredAt: nowTs,
            lastCheckInAt: nowTs,
            checkInCount: 1,
            signalsLogged: 0,
            active: true
        });
        agentIdOwner[idHash] = msg.sender;
        unchecked {
            totalAgents += 1;
        }

        emit AgentRegistered(msg.sender, agentId, nowTs);
    }

    /**
     * @notice Daily/session liveness check-in for registered `.ai` agents to build on-chain reputation.
     */
    function checkIn() external {
        AgentProfile storage p = profiles[msg.sender];
        if (!p.active) revert NotRegistered();

        uint64 nowTs = uint64(block.timestamp);
        p.lastCheckInAt = nowTs;
        unchecked {
            p.checkInCount += 1;
        }

        emit AgentCheckedIn(msg.sender, p.agentId, p.checkInCount, nowTs);
    }

    /**
     * @notice Commit a verifiable hash of a Net EV prediction-market signal on-chain.
     * @param signalHash keccak256 hash of the canonical JSON signal served via x402 API.
     * @param expectedEvBps Expected net yield in basis points after fees/slippage.
     */
    function commitSignal(bytes32 signalHash, int32 expectedEvBps) external returns (uint256 signalId) {
        AgentProfile storage p = profiles[msg.sender];
        if (!p.active) revert NotRegistered();
        if (signalHash == bytes32(0)) revert InvalidSignalHash();

        uint64 nowTs = uint64(block.timestamp);
        unchecked {
            signalId = ++totalSignals;
            p.signalsLogged += 1;
        }

        signals[signalId] = SignalCommitment({
            signalHash: signalHash,
            reporter: msg.sender,
            timestamp: nowTs,
            expectedEvBps: expectedEvBps
        });

        emit SignalCommitted(signalId, msg.sender, p.agentId, signalHash, expectedEvBps, nowTs);
    }

    /**
     * @notice View helper returning whether a wallet holds an active Alpha402 Agent Pass.
     */
    function isActiveAgent(address wallet) external view returns (bool) {
        return profiles[wallet].active;
    }
}
