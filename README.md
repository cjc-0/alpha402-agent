# Alpha402 — 50U Autonomous AI Agent Growth & Paid Intelligence Stack

An open-source, risk-first autonomous trading and **x402 / B402** monetization framework built natively on **Binance Agentic Wallet (`baw` CLI)** and **BNB Chain Agent ID (`.ai`)**.

## Architecture

1. **50U Capital & Risk Governance ([AGENTS.md](./AGENTS.md))**
   - 4 isolated pools (`20% Safety/Gas`, `50% Prediction & Campaigns`, `20% Satellite High-RR`, `10% x402 Tools`).
   - **Net EV Gate**: Every trade must clear `Gross Profit - (Platform Fee + DEX Fee + Gas + Slippage + Expected Fail Gas) > 0`.
   - **Dynamic High-Water Mark (HWM) 3-Tier Circuit Breakers**: Auto-downgrades at `16% / 30% / 50%` drawdown from `max(50U, HWM)`.
2. **Live Prediction Market +EV Scanner ([src/prediction_scanner/scanner.py](./src/prediction_scanner/scanner.py))**
   - Queries `baw prediction market list --sortBy END_DATE --orderBy ASC` and live `order-book` (never stale `last-trade-price`).
   - Detects End-Game Discount (`<= 7d` expiry) and Binary Rebalance (`YES + NO < $1`) with One-Leg Fill depth protection.
3. **x402 v2 / B402 Paid Signal Server ([src/x402_server/server.py](./src/x402_server/server.py))**
   - Zero-dependency HTTP 402 v2 server monetizing live prediction signals at `$0.02/call` on BSC (`USDT`) and Base (`USDC`).
   - Production fail-closed Facilitator `/verify` + `/settle` integration, strict `payTo/asset/amount` enforcement, `ReplayGuard`, and isolated cloud deploy configs ([src/x402_server/deploy/](./src/x402_server/deploy/)).
4. **BNB Chain Agent ID On-Chain Pass ([src/contracts/Alpha402AgentPass.sol](./src/contracts/Alpha402AgentPass.sol))**
   - Non-custodial, zero-fund-risk Solidity registry allowing `.ai` Agent ID wallets to register, check in, and commit verifiable Net EV signal hashes on-chain.
   - **Live on BNB Smart Chain (`chainId: 56`)**: [`0xafaf97ad02eb23d5184b746a2a0da96a0120bd0a`](https://bscscan.com/address/0xafaf97ad02eb23d5184b746a2a0da96a0120bd0a) (Deploy Tx: `0x4150a496f3403bcf9c02927d83f680b17dcbe3a9370c170149160e9a3559bc6b`, Agent #1 `windleaf.ai` Registration Tx: `0x4551c991a919a9aebb56e7e40afe8f0b247f559f6503c58084139fd81c3713ee`).
   - Deterministic `solc 0.8.24` CREATE2 build & safe preview helpers ([scripts/compile_contract.mjs](./scripts/compile_contract.mjs), [scripts/deploy_contract_preview.py](./scripts/deploy_contract_preview.py)).
5. **Companion AI Agent Skill ([src/agent_skill/](./src/agent_skill/SKILL.md))**
   - Plug-and-play Node CLI enabling any external Agent to consume Alpha402 signals via `baw x402-payment`.

## Directory Layout

- `docs/` — Research reports, master plan, active campaign & hackathon trackers
- `src/` — Core modules (`prediction_scanner/`, `x402_server/`, `contracts/`)
- `scripts/` — SSOT ledger CLI (`ledger_cli.py`), read-only wallet health check (`wallet_health_check.py`), atomic prediction executor (`execute_prediction_order.py`)
- `configs/` — Risk limit templates (`risk_limits.example.json`)
- `data/` — SSOT ledger (`ledger.json`), campaign tracker (`campaigns.json`), live scan cache (`live_signals.json`)
- `tests/` — Automated unit & end-to-end test suite

## Quick Verification

```bash
python3 -m unittest discover -s tests -v
python3 scripts/ledger_cli.py status
python3 scripts/wallet_health_check.py
```
