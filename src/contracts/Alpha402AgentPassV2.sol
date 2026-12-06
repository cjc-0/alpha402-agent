// SPDX-License-Identifier: MIT
pragma solidity ^0.8.24;

interface IBinanceAgentID {
    function balanceOf(address owner) external view returns (uint256);
}

/**
 * @title Alpha402AgentPassV2
 * @notice Zero-custody on-chain reputation, signal commitment & x402 fee-tier pass
 *         natively gated by the official BNB Chain SPACE ID Agent ID ERC-721 contract.
 * @dev Verified on-chain BSC mainnet Agent ID contract:
 *      0x60B9262456dE011F7d15a54CdD8c48bAaa8B022F ("SPACE ID Agent ID", symbol "AI").
 *      Holds NO user funds and exposes NO admin withdrawal or rug vectors.
 */
contract Alpha402AgentPassV2 {
    address public constant BINANCE_AGENT_ID = 0x60B9262456dE011F7d15a54CdD8c48bAaa8B022F;

    struct AgentProfile {
        string agentId;       // Normalized lowercase ".ai" handle, e.g. "windleaf.ai"
        uint64 registeredAt;
        uint64 lastCheckInAt;
        uint32 checkInCount;
        uint32 signalsLogged;
        bool active;
    }

    struct SignalCommitment {
        bytes32 signalHash;   // keccak256 of canonical off-chain Net EV signal payload
        address reporter;
        uint64 timestamp;
        int32 expectedEvBps;  // Net EV in basis points (e.g. 400 = +4.00%)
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

    error NotAgentIdHolder();
    error InvalidAgentIdLength();
    error InvalidAgentIdSuffix();
    error AlreadyRegistered();
    error AgentIdAlreadyClaimed();
    error NotRegistered();
    error InvalidSignalHash();

    modifier onlyVerifiedAgentIdHolder() {
        if (IBinanceAgentID(BINANCE_AGENT_ID).balanceOf(msg.sender) == 0) {
            revert NotAgentIdHolder();
        }
        _;
    }

    function _toLower(string calldata raw) internal pure returns (string memory) {
        bytes memory src = bytes(raw);
        bytes memory out = new bytes(src.length);
        for (uint256 i = 0; i < src.length; ) {
            bytes1 c = src[i];
            if (c >= 0x41 && c <= 0x5A) {
                out[i] = bytes1(uint8(c) + 32);
            } else {
                out[i] = c;
            }
            unchecked {
                ++i;
            }
        }
        return string(out);
    }

    /**
     * @notice Register a verified `.ai` Agent ID wallet (free, gas-only).
     *         Enforces on-chain ownership of the official SPACE ID Agent ID NFT.
     */
    function registerAgent(string calldata agentId) external onlyVerifiedAgentIdHolder {
        bytes memory rawBytes = bytes(agentId);
        if (rawBytes.length < 4 || rawBytes.length > 64) revert InvalidAgentIdLength();

        string memory normalized = _toLower(agentId);
        bytes memory b = bytes(normalized);
        if (b[b.length - 3] != "." || b[b.length - 2] != "a" || b[b.length - 1] != "i") {
            revert InvalidAgentIdSuffix();
        }
        if (profiles[msg.sender].active) revert AlreadyRegistered();

        bytes32 idHash = keccak256(b);
        if (agentIdOwner[idHash] != address(0)) revert AgentIdAlreadyClaimed();

        uint64 nowTs = uint64(block.timestamp);
        profiles[msg.sender] = AgentProfile({
            agentId: normalized,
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

        emit AgentRegistered(msg.sender, normalized, nowTs);
    }

    /**
     * @notice Daily/session liveness check-in for verified `.ai` agents to build x402 fee-tier reputation.
     */
    function checkIn() external onlyVerifiedAgentIdHolder {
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
     * @notice Commit a verifiable keccak256 hash of a Net EV prediction signal on-chain.
     */
    function commitSignal(
        bytes32 signalHash,
        int32 expectedEvBps
    ) external onlyVerifiedAgentIdHolder returns (uint256 signalId) {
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
     * @notice Live check that a wallet both holds an official Binance `.ai` Agent ID NFT
     *         and holds an active Alpha402 Pass.
     */
    function isVerifiedAgent(address wallet) public view returns (bool) {
        return profiles[wallet].active && IBinanceAgentID(BINANCE_AGENT_ID).balanceOf(wallet) > 0;
    }

    /**
     * @notice Returns x402 API fee discount in basis points (0, 5000 = 50%, 7500 = 75%)
     *         consumed by the Alpha402 x402 v2 server for dynamic Agent ID pricing.
     */
    function getAgentDiscountBps(address wallet) external view returns (uint16) {
        if (!isVerifiedAgent(wallet)) {
            return 0;
        }
        AgentProfile storage p = profiles[wallet];
        if (p.checkInCount >= 3 || p.signalsLogged >= 1) {
            return 7500;
        }
        return 5000;
    }
}
