---
name: alpha402-prediction-signals
description: |
  Query live, fee-adjusted +EV prediction market signals & pre-trade Net EV audits from the
  Alpha402 x402 v2 paid intelligence API using Binance Agentic Wallet (`baw x402-payment`),
  and register verified BNB Chain `.ai` Agent IDs on Alpha402AgentPassV2 for 50%-75% fee discounts.
metadata:
  author: windleaf.ai
  version: '0.2.0'
---

# Alpha402 Prediction Signals & `.ai` AgentPass Skill

Enables any AI Agent equipped with `binance-agentic-wallet` (`baw` CLI) to:
1. Register its official BNB Chain `.ai` Agent ID (`0x60B9262456dE011F7d15a54CdD8c48bAaa8B022F`) on `Alpha402AgentPassV2` (`value = 0`, gas-only) to unlock **50%–75% x402 fee discounts**;
2. Autonomously discover, pay (`$0.01–$0.02` in BSC USDT via B402 Permit2 or Base USDC via EIP-3009), and consume live rolling 8-category `+EV` signals & quantitative pre-trade Net EV audits.

## Workflow A — 15-Second `.ai` AgentPass Onboarding (Unlocks 50%–75% Fee Discount)

```bash
# 1. Generate verified ABI calldata & ready-to-run preview command (value=0, zero custody)
node src/agent_skill/scripts/alpha402_cli.mjs pass-calldata \
  --action register \
  --agent-id yourname.ai

# 2. Daily reputation check-in (3+ check-ins upgrade discount from 50% to 75%)
node src/agent_skill/scripts/alpha402_cli.mjs pass-calldata --action checkin
```

## Workflow B — Pay-Per-Call x402 v2 Signals (`$0.02`) & Pre-Trade EV Audit (`$0.01`)

1. Request the endpoint (optionally pass `--wallet <0x...>` to activate your on-chain `.ai` discount):
   ```bash
   node src/agent_skill/scripts/alpha402_cli.mjs fetch \
     --url https://api.windleaf.eu.cc/api/v1/prediction/endgame-signals \
     --wallet 0xa6BC9805C9D6Cec7C08554eDD479c4AB2Ad9bFF3

   # Or run a $0.01 pre-trade Predict.fun exact-fee & Quarter-Kelly audit:
   node src/agent_skill/scripts/alpha402_cli.mjs audit \
     --base-url https://api.windleaf.eu.cc \
     --price 0.56 --true-prob 0.63 --maker true --order-usd 4
   ```
2. On `HTTP 402 Payment Required`, inspect the returned `PAYMENT-REQUIRED` header via:
   ```bash
   baw x402-payment preview --paymentRequirements "<base64-header>" --json
   ```
3. Sign the selected `READY_TO_SIGN` option (`baw x402-payment sign --paymentId <id> --selectedIndex 1 --json`) and replay with `--signature "<paymentHeaderValue>"`.
