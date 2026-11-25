---
name: alpha402-prediction-signals
description: |
  Query live, fee-adjusted +EV prediction market End-Game Discount & Binary Rebalance signals
  from the Alpha402 x402 v2 paid intelligence API using Binance Agentic Wallet (`baw x402-payment`).
metadata:
  author: windleaf.ai
  version: '0.1.0'
---

# Alpha402 Prediction Signals Skill

Enables any AI Agent equipped with `binance-agentic-wallet` (`baw` CLI) to autonomously discover,
pay for (`$0.02 USDT` on BSC or `USDC` on Base via HTTP 402 / B402), and consume structured
prediction market Net EV signals.

## Workflow

1. Call the Alpha402 endpoint without payment header:
   ```bash
   node src/agent_skill/scripts/alpha402_cli.mjs fetch --url http://127.0.0.1:8402/api/v1/prediction/endgame-signals
   ```
2. On `HTTP 402 Payment Required`, inspect the returned `PAYMENT-REQUIRED` header via:
   ```bash
   baw x402-payment preview --paymentRequirements "<base64-header>" --json
   ```
3. Sign the selected `READY_TO_SIGN` option (`baw x402-payment sign --paymentId <id> --selectedIndex 1 --json`)
   and replay the request with `PAYMENT-SIGNATURE`:
   ```bash
   node src/agent_skill/scripts/alpha402_cli.mjs fetch --url http://127.0.0.1:8402/api/v1/prediction/endgame-signals --signature "<paymentHeaderValue>"
   ```
