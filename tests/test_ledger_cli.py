import json
import sys
import tempfile
import unittest
from decimal import Decimal
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
import ledger_cli  # noqa: E402


class TestLedgerCli(unittest.TestCase):
    def setUp(self) -> None:
        self.base_ledger = {
            "schema_version": "1.0.0",
            "created_at": "2026-11-25T04:00:00Z",
            "updated_at": "2026-11-25T04:00:00Z",
            "currency": "USDT",
            "initial_capital": 50.0,
            "high_water_mark": 50.0,
            "pools": {
                "safety_gas": 10.0,
                "steady_campaign": 25.0,
                "satellite_high_rr": 10.0,
                "commercial_tools": 5.0,
            },
            "entries": [],
        }

    def test_initial_equity_is_50(self) -> None:
        self.assertEqual(ledger_cli.compute_equity(self.base_ledger), Decimal("50.0"))

    def test_net_ev_gate(self) -> None:
        passed = ledger_cli.evaluate_net_ev(
            gross_profit=Decimal("5.00"),
            platform_fee=Decimal("0.05"),
            gas_cost=Decimal("0.02"),
            slippage_cost=Decimal("0.10"),
        )
        self.assertTrue(passed["passed"])
        self.assertEqual(passed["net_ev_usd"], 4.83)

        failed = ledger_cli.evaluate_net_ev(
            gross_profit=Decimal("0.10"),
            platform_fee=Decimal("0.08"),
            gas_cost=Decimal("0.05"),
        )
        self.assertFalse(failed["passed"])
        self.assertEqual(failed["net_ev_usd"], -0.03)

    def test_static_and_dynamic_hwm_circuit_breakers(self) -> None:
        # 50U baseline checks
        self.assertEqual(
            ledger_cli.evaluate_circuit_breaker(Decimal("45.00"), Decimal("50.00"))["level"],
            "NORMAL",
        )
        self.assertEqual(
            ledger_cli.evaluate_circuit_breaker(Decimal("42.00"), Decimal("50.00"))["level"],
            "YELLOW",
        )
        self.assertEqual(
            ledger_cli.evaluate_circuit_breaker(Decimal("35.00"), Decimal("50.00"))["level"],
            "ORANGE",
        )
        self.assertEqual(
            ledger_cli.evaluate_circuit_breaker(Decimal("25.00"), Decimal("50.00"))["level"],
            "RED",
        )

        # Dynamic HWM check: grew to 200U then dropped to 100U -> 50% drawdown -> RED
        res = ledger_cli.evaluate_circuit_breaker(Decimal("100.00"), Decimal("200.00"))
        self.assertEqual(res["level"], "RED")
        self.assertEqual(res["drawdown_pct"], 50.0)

        # Dynamic HWM check: grew to 100U then dropped to 84U -> 16% drawdown -> YELLOW
        res_y = ledger_cli.evaluate_circuit_breaker(Decimal("84.00"), Decimal("100.00"))
        self.assertEqual(res_y["level"], "YELLOW")

    def test_record_entry_updates_pool_and_hwm(self) -> None:
        entry = ledger_cli.record_entry(
            self.base_ledger,
            pool="steady_campaign",
            engine="engine1_campaign",
            direction="INCOME",
            chain="BSC",
            contract_address="N/A",
            gross_pnl=Decimal("5.00"),
            fee_gas_cost=Decimal("0.12"),
            tx_or_order_id="campaign_pred_202611",
            note="Prediction market sharing reward",
        )
        self.assertEqual(entry["net_pnl_usd"], 4.88)
        self.assertEqual(self.base_ledger["pools"]["steady_campaign"], 29.88)
        self.assertEqual(self.base_ledger["high_water_mark"], 54.88)

    def test_record_entry_rejects_negative_pool_balance(self) -> None:
        with self.assertRaises(ValueError):
            ledger_cli.record_entry(
                self.base_ledger,
                pool="commercial_tools",
                engine="engine3_x402",
                direction="EXPENSE",
                chain="BSC",
                contract_address="N/A",
                gross_pnl=Decimal("0"),
                fee_gas_cost=Decimal("6.00"),
                tx_or_order_id="over_budget",
            )

    def test_real_ledger_file_is_valid(self) -> None:
        real_ledger = ledger_cli.load_ledger(ledger_cli.DEFAULT_LEDGER_PATH)
        expected = ledger_cli.d(real_ledger["initial_capital"]) + sum(
            (ledger_cli.d(e["net_pnl_usd"]) for e in real_ledger.get("entries") or []),
            Decimal("0"),
        )
        self.assertEqual(ledger_cli.compute_equity(real_ledger), expected)
        self.assertGreaterEqual(ledger_cli.compute_equity(real_ledger), Decimal("0"))

    def test_save_and_reload(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            p = Path(tmpdir) / "ledger.json"
            ledger_cli.save_ledger(p, self.base_ledger)
            reloaded = ledger_cli.load_ledger(p)
            self.assertEqual(reloaded["initial_capital"], 50.0)


if __name__ == "__main__":
    unittest.main()
