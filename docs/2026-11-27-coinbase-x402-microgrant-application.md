# AgentGuard Alpha402 — Coinbase x402 Impact Micro-Grants Application Pack

> **Target Program**: Coinbase x402 Impact Micro-Grants (up to `$3,000 USDC`, rolling review)  
> **Project**: AgentGuard Alpha402 (`windleaf.ai`)  
> **Live x402 v2 Endpoint**: `https://api.windleaf.eu.cc`  
> **Discovery Manifest**: `https://api.windleaf.eu.cc/.well-known/x402.json` & `https://api.windleaf.eu.cc/openapi.json`  
> **Open-Source Repo**: `https://github.com/cjc-0/alpha402-agent`  
> **Primary Payout / PayTo Wallet**: `0xa6BC9805C9D6Cec7C08554eDD479c4AB2Ad9bFF3`

---

## 1. Project Summary (Copy-Paste)

**AgentGuard Alpha402** is an open-source, zero-dependency **x402 v2** paid intelligence stack and quantitative risk gate for autonomous prediction-market agents, deployed live on Cloudflare Workers (`https://api.windleaf.eu.cc`) and backed by a real `$50 USDT` live Binance Agentic Wallet account (`windleaf.ai`).

Instead of treating x402 as a toy paywall demo, Alpha402 demonstrates a complete machine-to-machine economic loop:
1. **Two Live x402 v2 Paid SKUs** accepting both **Base USDC (EIP-3009)** and **BNB Chain USDT (Permit2)** via PayAI Mainnet Facilitator (`/verify` + `/settle`, fail-closed):
   - `GET /api/v1/prediction/endgame-signals` (`$0.02` base): Rolling 8-category live prediction-market orderbook feed with exact fee-adjusted Net EV, 2-leg bracket monotonicity arbitrage, and cross-venue lag signals.
   - `GET /api/v1/prediction/ev-audit` (`$0.01` base): Pre-trade quantitative audit computing exact Predict.fun `r * min(p, 1-p)` fees, breakeven win probability, Quarter-Kelly sizing, and negative-EV trap rejection.
2. **Native On-Chain Identity-Gated Dynamic x402 Pricing**: Verified BNB Chain `.ai` Agent ID holders registered in our zero-custody contract `Alpha402AgentPassV2` (`0xB851e679A6Ee3CD64C59c5680dB4c987be5875Ba`) automatically receive **50%–75% fee discounts** dynamically reflected in the `PAYMENT-REQUIRED` header via `X-AGENT-WALLET`.
3. **Full x402 v2 Bazaar Compliance**: Implements official `extensions.bazaar` (`info` + JSON Schema 2020-12 `schema`), `/.well-known/x402.json`, `/openapi.json`, per-isolate `ReplayGuard`, and an interactive **Judge Workbench** at `GET /`.
4. **Companion Zero-Dependency Agent Skill (`src/agent_skill/`)**: Enables any external AI Agent to discover, preview, sign, and consume Alpha402 x402 APIs in 2 CLI commands.

---

## 2. Verifiable Mainnet Proofs & Metrics

- **Live Mainnet x402 v2 Settlement Tx (BNB Chain via PayAI Facilitator)**:  
  `https://bscscan.com/tx/0xfec0176655a3913a5cc2bb0400119f25283de1cbe0a178ef1b3d45e7ed7148ea`  
  *(Settled `$0.0025 BSC USDT` after 75% on-chain `.ai` Agent ID discount on `GET /api/v1/prediction/ev-audit` — reproducible via `python3 scripts/test_live_x402_settlement.py`.)*
- **Verified Zero-Custody Identity Contract (`Alpha402AgentPassV2`)**:  
  `https://bscscan.com/address/0xB851e679A6Ee3CD64C59c5680dB4c987be5875Ba` *(Sourcify Exact Match `matchId: 60011563`)*
- **Automated Test Coverage**: `57/57` passing unit, contract-security, Cloudflare Worker parity, quantitative pricing/arbitrage, and cross-process E2E tests (`python3 -m unittest discover -s tests -v`).

---

## 3. Grant Milestone Plan (If Awarded)

1. **Multi-Chain x402 Settlement Telemetry**: Add Base Mainnet USDC EIP-3009 live settlement proof alongside BSC Permit2 and publish public latency/settlement metrics on `/health`.
2. **Expanded Paid Quant SKUs**: Launch `/api/v1/prediction/cross-venue-arb` (verified Polymarket ↔ Predict.fun lag feed) and `/api/v1/risk/hwm-check` (reusable HWM circuit-breaker audit API for third-party trading agents).
3. **Open-Source Reference Template**: Extract our zero-dependency Cloudflare Workers x402 v2 + Bazaar `info+schema` + on-chain NFT discount middleware into a reusable starter template for x402 builders.

---

## 4. X / Twitter Demo Video Post Copy (<= 280 chars)

```text
Built AgentGuard Alpha402: a live x402 v2 prediction-market Net EV & risk-gate API on @base & BNB Chain (real mainnet settlement + 60/60 tests).

Workbench: https://api.windleaf.eu.cc
Code: https://github.com/cjc-0/alpha402-agent

Applying for x402 / Builder Grants @coinbaseDev @base
```
