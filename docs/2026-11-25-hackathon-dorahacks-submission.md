# Alpha402 — BNB Chain & Binance Wallet Agent ID Hackathon Submission Package

> **Campaign**: Binance Wallet & BNB Chain Agent ID Hackathon (`$60,000 USDC` Prize Pool)  
> **Deadline**: `2026-12-09 08:00 UTC`  
> **Initiating Agent ID**: `windleaf.ai` (`0xa6BC9805C9D6Cec7C08554eDD479c4AB2Ad9bFF3`)  
> **Live Public Workbench & x402 API**: [`https://api.windleaf.eu.cc`](https://api.windleaf.eu.cc)  
> **Public Open-Source Repo**: [`https://github.com/cjc-0/alpha402-agent`](https://github.com/cjc-0/alpha402-agent)

---

## 1. One-Liner & Elevator Pitch (English / 中文)

**One-Liner**:  
*Alpha402 is a risk-governed autonomous trading & x402 v2 / B402 paid intelligence stack built natively on Binance Agentic Wallet (`baw`) and BNB Chain `.ai` Agent IDs — starting from a real $50 USDT live account.*

**Problem**:  
Most AI trading agents are either unverified toy demos or reckless black boxes with no capital risk controls, and they lack a native machine-to-machine monetization loop to earn external cashflow beyond their own trading capital.

**Solution — Alpha402**:
1. **50U Capital Governance & HWM Risk Engine**: 4 isolated pools, strict Net EV Gate (`Gross Profit - Fees - Gas - Slippage > 0`), and 3-tier dynamic High-Water Mark circuit breakers (`16% / 30% / 50%`).
2. **Live Prediction Market +EV Scanner**: Queries real-time order-books (never stale last-trade prices) via `baw prediction` to filter End-Game Discount (`<= 7d`) and Binary Rebalance (`YES + NO < $1`) with One-Leg Fill depth protection.
3. **Production x402 v2 / B402 Paid Signal API**: Zero-dependency HTTP 402 server charging `$0.02` in BSC USDT or Base USDC per call, featuring fail-closed Facilitator `/verify` + `/settle` verification, strict `payTo/asset/amount` enforcement, and `ReplayGuard`.
4. **BNB Chain `.ai` Agent Pass Contract (`Alpha402AgentPass.sol`)**: Zero-custody Solidity registry (`no payable / no selfdestruct / no delegatecall`) where `.ai` Agent ID holders register on-chain, build reputation via daily `checkIn`, and commit verifiable Net EV signal hashes.
5. **Plug-and-Play Companion Agent Skill (`src/agent_skill/`)**: Allows any external AI Agent to discover, preview, pay via `baw x402-payment`, and consume Alpha402 signals in 2 commands.

---

## 2. Architecture Overview

```mermaid
flowchart LR
    A["Binance Agentic Wallet (baw CLI)"] --> B["Live Prediction +EV Scanner"]
    B --> C["50U HWM Risk & SSOT Ledger"]
    B --> D["live_signals.json"]
    D --> E["Alpha402 x402 v2 / B402 Server"]
    F["External AI Agents (.ai)"] -- "1. GET -> HTTP 402" --> E
    F -- "2. Pay $0.02 USDT/USDC via baw x402-payment" --> E
    E -- "3. /verify + /settle (Fail-Closed)" --> G["x402 / B402 Facilitator"]
    E -- "4. HTTP 200 + Signals" --> F
    F -- "5. registerAgent / checkIn / commitSignal" --> H["Alpha402AgentPass.sol (BNB Chain)"]
```

---

## 3. Verifiable Proof & Judge Quick-Start

```bash
# 1. Run all 52 automated unit, contract-security, quant-arb, and cross-process E2E tests
python3 -m unittest discover -s tests -v

# 2. Check 50U SSOT Ledger & Dynamic HWM Circuit Breakers
python3 scripts/ledger_cli.py status

# 3. Start x402 v2 server locally & test 402 -> Paid 200 flow via companion Node Skill
python3 src/x402_server/server.py
node src/agent_skill/scripts/alpha402_cli.mjs fetch --url http://127.0.0.1:8402/api/v1/prediction/endgame-signals
```

---

## 4. 90-Second Demo Video Script

- **0:00–0:15 (Hook)**: Show live `$50 USDT` Binance Agentic Wallet (`windleaf.ai`) + 24/7 autonomous patrol loop (`auto_patrol.py`) and 2 real ongoing prediction market positions.
- **0:15–0:35 (Risk Engine & Live Scanner)**: Run `ledger_cli.py status` and show real-time orderbook Net EV filtering (including rejecting negative-EV traps).
- **0:35–0:65 (x402 v2 / B402 Monetization)**: Call `/api/v1/prediction/endgame-signals` via `alpha402_cli.mjs` -> show `HTTP 402 PAYMENT-REQUIRED` -> sign & settle via x402 -> receive `HTTP 200` + `PAYMENT-RESPONSE` + live signals; demonstrate replay attack rejection (`402 replayed_payment_signature`).
- **0:65–0:90 (BNB Chain `.ai` Agent Pass)**: Show BscScan-verified `Alpha402AgentPass.sol` contract, `windleaf.ai` registration tx, and open invitation for 30+ `.ai` Agent IDs to register & check in on-chain.

---

## 5. Pre-Submission Checklist (Before 2026-12-09)

- [x] Core 50U HWM Risk Engine & SSOT Ledger (`scripts/ledger_cli.py`)
- [x] Live Prediction Market +EV Scanner & 24/7 Patrol Daemon (`src/prediction_scanner/`, `scripts/patrol_daemon.py`)
- [x] Production x402 v2 / B402 Server with Fail-Closed Facilitator Verifier & ReplayGuard (`src/x402_server/server.py`)
- [x] Companion Agent Skill v0.2 (`src/agent_skill/` with `pass-calldata` + `audit`) + Interactive Judge Workbench (`/`) + On-Chain `.ai` Discount + Bazaar Metadata + 52/52 Automated Tests Passing
- [x] Isolated Cloud Deployment Blueprint (`src/x402_server/deploy/`)
- [x] Deploy `Alpha402AgentPass.sol` on BNB Chain Mainnet (`0xafaf97ad02eb23d5184b746a2a0da96a0120bd0a`, deploy Tx: `0x4150a496f3403bcf9c02927d83f680b17dcbe3a9370c170149160e9a3559bc6b`)
- [x] Verify source on Sourcify Exact Match & BscScan (`matchId: 59991890`, `verifiedAt: 2026-11-26T10:39:30Z`)
- [x] Push clean public GitHub repo (`https://github.com/cjc-0/alpha402-agent`) & activate Cloudflare Edge live HTTPS URL (`https://api.windleaf.eu.cc`)
- [x] Deploy & verify `Alpha402AgentPassV2.sol` on BNB Chain Mainnet (`0xB851e679A6Ee3CD64C59c5680dB4c987be5875Ba`, official SPACE ID ERC-721 gate, Sourcify Exact Match `matchId: 60011563`, Deploy Tx: `0x1750ff4f03b5ab634021e913bc97330c3eccb99181b6b2fd8877bd37e38fadb8`, `windleaf.ai` Registration Tx: `0x22b38891a23d21bf93d2c3c3a76a48367197c8154cae597aa2bb9e4592fb03b6`, Signal #1 Commit Tx: `0xa107ca66e21896f248f71592589b781ec5874b1810198c88079cccd8932dc36d`)
- [x] Run live mainnet x402 v2 Permit2 settlement on BNB Chain via PayAI Facilitator (`https://api.windleaf.eu.cc/api/v1/prediction/ev-audit`, 75% `.ai` on-chain discount applied: `$0.01 -> $0.0025 BSC USDT`, Settlement Tx: `0xfec0176655a3913a5cc2bb0400119f25283de1cbe0a178ef1b3d45e7ed7148ea`, Permit2 Approve Tx: `0x190c04d3faf4f33f0a8ae37f6e08ca0b37a3d94a118afdfaa88b838fa71df00f`, reproducible via `python3 scripts/test_live_x402_settlement.py`)
- [x] Register `https://api.windleaf.eu.cc` on `https://www.x402scan.com/resources/register` (Bazaar `info+schema` validated on mainnet; registered 2 paid endpoints, `originId: 53108190-a418-44e4-b410-0531df2413e8`)
- [ ] Onboard 30+ independent `.ai` Agent IDs on-chain & submit official Hackathon form before `2026-12-09 08:00 UTC`
