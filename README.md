# AgentGuard Alpha402 — BNB Chain Agent ID & x402 v2 Autonomous Intelligence Stack

An open-source, risk-governed autonomous prediction-market quantitative engine and **x402 v2 / B402** paid intelligence stack built natively on **Binance Agentic Wallet (`baw` CLI)** and **BNB Chain `.ai` Agent IDs** — operating live from a real **$50 USDT** account (`windleaf.ai`).

## Core Architecture

1. **50U Capital Governance & HWM Risk Engine ([AGENTS.md](./AGENTS.md), [scripts/ledger_cli.py](./scripts/ledger_cli.py))**
   - 4 isolated pools (`20% Safety/Gas`, `50% Prediction & Campaigns`, `20% Satellite High-RR`, `10% x402 Tools`).
   - **Strict Net EV Gate**: Rejects negative-EV traps unless `Gross Profit - (Platform Fee + DEX Fee + Gas + Slippage + Expected Fail Gas) > 0`.
   - **Dynamic High-Water Mark (HWM) 3-Tier Circuit Breakers**: Auto-downgrades at `16% / 30% / 50%` drawdown from `max($50, HWM)`.
2. **Quantitative Prediction Pricing & Arbitrage Engine ([src/prediction_scanner/](./src/prediction_scanner/))**
   - [pricing.py](./src/prediction_scanner/pricing.py): Exact Predict.fun symmetric Taker fee `r * min(p, 1 - p)`, Maker 0% fee + 25%–30% rebate, explicit probability lower-bound Net EV Gate, multi-level VWAP, and Student-t fat-tail Black-Scholes binary option bands.
   - [arb_engine.py](./src/prediction_scanner/arb_engine.py) & [cross_venue.py](./src/prediction_scanner/cross_venue.py): 2-leg Bracket Monotonicity Arbitrage (`A ⊂ B` with Free Gamma & 3x depth guard), `<= 5`-leg MECE Dutch Book, and fail-closed Polymarket Gamma/CLOB cross-venue lag scanner.
   - [scanner.py](./src/prediction_scanner/scanner.py): Rolling 8-category live orderbook cache with Bid-Ask Spread & Fake-Ask Trap Guard.
3. **Production x402 v2 / B402 Paid Signal & Audit Server ([src/x402_server/server.py](./src/x402_server/server.py) & Cloudflare Edge [`api.windleaf.eu.cc`](https://api.windleaf.eu.cc))**
   - Zero-dependency Python stdlib & Cloudflare Workers HTTP 402 v2 server accepting BSC `USDT` (B402 Permit2) and Base `USDC` (EIP-3009).
   - Fail-closed PayAI Mainnet Facilitator `/verify` + `/settle`, `ReplayGuard`, **Coinbase x402 Bazaar** compliant `info+schema` discovery metadata (`/.well-known/x402.json`, `/openapi.json`), and **Interactive Judge Workbench** on `GET /`.
   - Two paid SKUs: `/api/v1/prediction/endgame-signals` (`$0.02`) & `/api/v1/prediction/ev-audit` (`$0.01`), with **50%–75% on-chain fee discounts** for verified `.ai` Agent ID holders via `X-AGENT-WALLET`.
   - **Verified Live Mainnet x402 v2 Settlement Proof (BSC)**: [`0xfec0176655a3913a5cc2bb0400119f25283de1cbe0a178ef1b3d45e7ed7148ea`](https://bscscan.com/tx/0xfec0176655a3913a5cc2bb0400119f25283de1cbe0a178ef1b3d45e7ed7148ea) (`$0.0025 USDT` with 75% `windleaf.ai` on-chain discount via `scripts/test_live_x402_settlement.py`).
4. **Zero-Custody BNB Chain `.ai` AgentPass Contracts ([src/contracts/](./src/contracts/))**
   - **V2 Live & Verified on BSC Mainnet (Recommended)**: [`0xB851e679A6Ee3CD64C59c5680dB4c987be5875Ba`](https://bscscan.com/address/0xB851e679A6Ee3CD64C59c5680dB4c987be5875Ba) (Sourcify Exact Match `matchId: 60011563`; enforces live on-chain ownership of official SPACE ID Agent ID ERC-721 `0x60B9262456dE011F7d15a54CdD8c48bAaa8B022F`, lowercase normalization, and `getAgentDiscountBps()` 50% / 75% fee discounts; Deploy Tx: `0x1750ff4f03b5ab634021e913bc97330c3eccb99181b6b2fd8877bd37e38fadb8`; Agent #1 `windleaf.ai` Registration Tx: `0x22b38891a23d21bf93d2c3c3a76a48367197c8154cae597aa2bb9e4592fb03b6`; First Verifiable Net EV Signal Commit Tx: `0xa107ca66e21896f248f71592589b781ec5874b1810198c88079cccd8932dc36d`).
   - **V1 Legacy Verified on BSC Mainnet**: [`0xafaf97ad02eb23d5184b746a2a0da96a0120bd0a`](https://bscscan.com/address/0xafaf97ad02eb23d5184b746a2a0da96a0120bd0a) (Sourcify Exact Match `matchId: 59991890` + BscScan verified).
5. **Companion AI Agent Skill v0.2 ([src/agent_skill/](./src/agent_skill/SKILL.md))**
   - Zero-dependency Node CLI (`fetch`, `audit`, `pass-calldata`) enabling any external `.ai` Agent to register on-chain (`value = 0`) and consume Alpha402 x402 signals in 2 commands.

## Quick Verification (57/57 Automated Tests)

```bash
python3 -m unittest discover -s tests -v
python3 scripts/ledger_cli.py status
python3 src/x402_server/server.py
```

## One-Click Cloud Deployment (Render Free Tier)

This repository includes a root [`render.yaml`](./render.yaml) Blueprint and [`src/x402_server/deploy/Dockerfile`](./src/x402_server/deploy/Dockerfile) for instant HTTPS deployment.
