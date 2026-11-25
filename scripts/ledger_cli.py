#!/usr/bin/env python3
"""SSOT Ledger & Circuit-Breaker CLI for the 50U AI Agent Project.

Follows AGENTS.md sections 5 & 6:
- Tracks 4 isolated capital pools totaling initial 50.00 USDT
- Computes dynamic High-Water Mark (HWM) and 3-tier circuit breakers
- Evaluates Net EV Gate before any trade/campaign
- Appends immutable audit entries with full cost breakdown
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timezone
from decimal import Decimal, ROUND_HALF_UP
from pathlib import Path
from typing import Any

PROJECT_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_LEDGER_PATH = PROJECT_ROOT / "data" / "ledger.json"

VALID_POOLS = (
    "safety_gas",
    "steady_campaign",
    "satellite_high_rr",
    "commercial_tools",
)


def d(value: Any) -> Decimal:
    return Decimal(str(value))


def q2(value: Decimal) -> Decimal:
    return value.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def load_ledger(path: Path) -> dict[str, Any]:
    with path.open("r", encoding="utf-8") as f:
        return json.load(f)


def save_ledger(path: Path, data: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
        f.write("\n")


def compute_equity(ledger: dict[str, Any]) -> Decimal:
    pools = ledger["pools"]
    return sum((d(pools[k]) for k in VALID_POOLS), Decimal("0"))


def evaluate_circuit_breaker(equity: Decimal, hwm: Decimal) -> dict[str, Any]:
    effective_hwm = max(d("50.00"), hwm)
    drawdown = (
        (effective_hwm - equity) / effective_hwm
        if effective_hwm > 0
        else Decimal("0")
    )

    if equity <= d("25.00") or drawdown >= d("0.50"):
        level = "RED"
        action = "停止一切消耗本金的交易操作，100% 切换至零本金外部现金流模式"
    elif equity <= d("35.00") or drawdown >= d("0.30"):
        level = "ORANGE"
        action = "全面暂停主动链上交易，强制输出亏损归因复盘并重构参数"
    elif equity <= d("42.00") or drawdown >= d("0.16"):
        level = "YELLOW"
        action = "立即冻结高赔率卫星博弈池，仅允许确定性活动、只读研究与零本金开发变现"
    else:
        level = "NORMAL"
        action = "正常执行四池策略（严格遵守单笔敞口与 Net EV 准入）"

    return {
        "level": level,
        "equity_usd": float(q2(equity)),
        "hwm_usd": float(q2(effective_hwm)),
        "drawdown_pct": float((drawdown * d("100")).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)),
        "action": action,
    }


def evaluate_net_ev(
    gross_profit: Decimal,
    platform_fee: Decimal = Decimal("0"),
    dex_fee: Decimal = Decimal("0"),
    gas_cost: Decimal = Decimal("0"),
    slippage_cost: Decimal = Decimal("0"),
    expected_fail_gas: Decimal = Decimal("0"),
) -> dict[str, Any]:
    total_cost = platform_fee + dex_fee + gas_cost + slippage_cost + expected_fail_gas
    net_ev = gross_profit - total_cost
    return {
        "gross_profit_usd": float(q2(gross_profit)),
        "total_cost_usd": float(q2(total_cost)),
        "net_ev_usd": float(q2(net_ev)),
        "passed": net_ev > Decimal("0"),
    }


def record_entry(
    ledger: dict[str, Any],
    *,
    pool: str,
    engine: str,
    direction: str,
    chain: str,
    contract_address: str,
    gross_pnl: Decimal,
    fee_gas_cost: Decimal,
    tx_or_order_id: str,
    note: str = "",
) -> dict[str, Any]:
    if pool not in VALID_POOLS:
        raise ValueError(f"Invalid pool '{pool}'. Must be one of {VALID_POOLS}")

    net_pnl = gross_pnl - fee_gas_cost
    new_pool_balance = d(ledger["pools"][pool]) + net_pnl
    if new_pool_balance < Decimal("0"):
        raise ValueError(
            f"Pool '{pool}' balance would become negative ({q2(new_pool_balance)} USDT)."
        )

    now = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    entry = {
        "id": len(ledger["entries"]) + 1,
        "timestamp": now,
        "pool": pool,
        "engine": engine,
        "direction": direction,
        "chain": chain,
        "contract_address": contract_address,
        "gross_pnl_usd": float(q2(gross_pnl)),
        "fee_gas_cost_usd": float(q2(fee_gas_cost)),
        "net_pnl_usd": float(q2(net_pnl)),
        "tx_or_order_id": tx_or_order_id,
        "note": note,
    }

    ledger["pools"][pool] = float(q2(new_pool_balance))
    ledger["entries"].append(entry)
    equity = compute_equity(ledger)
    hwm = max(d(ledger.get("high_water_mark", 50.0)), equity)
    ledger["high_water_mark"] = float(q2(hwm))
    ledger["updated_at"] = now
    return entry


def cmd_status(args: argparse.Namespace) -> int:
    ledger = load_ledger(Path(args.ledger))
    equity = compute_equity(ledger)
    hwm = d(ledger.get("high_water_mark", 50.0))
    cb = evaluate_circuit_breaker(equity, hwm)
    initial = d(ledger.get("initial_capital", 50.0))
    total_pnl = equity - initial
    milestones = [100.0, 250.0, 500.0]
    next_milestone = next((m for m in milestones if float(equity) < m), None)

    out = {
        "updated_at": ledger.get("updated_at"),
        "initial_capital_usd": float(q2(initial)),
        "total_equity_usd": float(q2(equity)),
        "total_net_pnl_usd": float(q2(total_pnl)),
        "roi_pct": float(((total_pnl / initial) * d("100")).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)),
        "pools": ledger["pools"],
        "entry_count": len(ledger["entries"]),
        "circuit_breaker": cb,
        "next_profit_lock_milestone_usd": next_milestone,
    }
    print(json.dumps(out, ensure_ascii=False, indent=2))
    return 0


def cmd_net_ev(args: argparse.Namespace) -> int:
    result = evaluate_net_ev(
        gross_profit=d(args.gross),
        platform_fee=d(args.platform_fee),
        dex_fee=d(args.dex_fee),
        gas_cost=d(args.gas),
        slippage_cost=d(args.slippage),
        expected_fail_gas=d(args.fail_gas),
    )
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0 if result["passed"] else 1


def cmd_record(args: argparse.Namespace) -> int:
    path = Path(args.ledger)
    ledger = load_ledger(path)
    entry = record_entry(
        ledger,
        pool=args.pool,
        engine=args.engine,
        direction=args.direction,
        chain=args.chain,
        contract_address=args.contract,
        gross_pnl=d(args.gross_pnl),
        fee_gas_cost=d(args.cost),
        tx_or_order_id=args.ref,
        note=args.note,
    )
    save_ledger(path, ledger)
    equity = compute_equity(ledger)
    cb = evaluate_circuit_breaker(equity, d(ledger["high_water_mark"]))
    print(json.dumps({"recorded": entry, "circuit_breaker": cb}, ensure_ascii=False, indent=2))
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="50U SSOT Ledger & Risk CLI")
    parser.add_argument("--ledger", default=str(DEFAULT_LEDGER_PATH), help="Path to ledger.json")
    sub = parser.add_subparsers(dest="command", required=True)

    p_status = sub.add_parser("status", help="Show equity, pools, and circuit-breaker status")
    p_status.set_defaults(func=cmd_status)

    p_ev = sub.add_parser("net-ev", help="Evaluate Net EV Gate before trading")
    p_ev.add_argument("--gross", required=True, help="Expected gross profit in USD")
    p_ev.add_argument("--platform-fee", default="0")
    p_ev.add_argument("--dex-fee", default="0")
    p_ev.add_argument("--gas", default="0")
    p_ev.add_argument("--slippage", default="0")
    p_ev.add_argument("--fail-gas", default="0")
    p_ev.set_defaults(func=cmd_net_ev)

    p_rec = sub.add_parser("record", help="Record a realized trade or cashflow entry")
    p_rec.add_argument("--pool", required=True, choices=VALID_POOLS)
    p_rec.add_argument("--engine", required=True, help="Strategy engine name (e.g. engine1_campaign)")
    p_rec.add_argument("--direction", required=True, help="e.g. INCOME, BUY_SELL, REDEEM, EXPENSE")
    p_rec.add_argument("--chain", default="BSC")
    p_rec.add_argument("--contract", default="N/A")
    p_rec.add_argument("--gross-pnl", required=True)
    p_rec.add_argument("--cost", default="0", help="Total fees + gas in USD")
    p_rec.add_argument("--ref", required=True, help="TxHash / OrderId / CampaignRef")
    p_rec.add_argument("--note", default="")
    p_rec.set_defaults(func=cmd_record)

    return parser


def main() -> int:
    parser = build_parser()
    args = parser.parse_args()
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
