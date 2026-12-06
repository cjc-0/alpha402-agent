import json
import sys
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.error import HTTPError
from urllib.request import Request, urlopen

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src" / "x402_server"))
import server as x402_server  # noqa: E402


class TestX402Server(unittest.TestCase):
    def setUp(self) -> None:
        self.httpd = x402_server.create_server(
            host="127.0.0.1",
            port=0,
            pay_to="0x1111111111111111111111111111111111111111",
            price_usd="0.02",
        )
        self.port = self.httpd.server_address[1]
        self.thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)
        self.thread.start()

    def tearDown(self) -> None:
        self.httpd.shutdown()
        self.httpd.server_close()
        self.thread.join(timeout=2)

    def test_root_judge_dashboard_html(self) -> None:
        with urlopen(f"http://127.0.0.1:{self.port}/") as resp:
            self.assertEqual(resp.status, 200)
            self.assertIn("text/html", resp.headers.get("Content-Type", ""))
            html = resp.read().decode("utf-8")
            self.assertIn("AgentGuard Alpha402", html)
            self.assertIn("0xB851e679A6Ee3CD64C59c5680dB4c987be5875Ba", html)
            self.assertIn("windleaf.ai", html)

    def test_health_endpoint(self) -> None:
        with urlopen(f"http://127.0.0.1:{self.port}/health") as resp:
            self.assertEqual(resp.status, 200)
            body = json.loads(resp.read().decode("utf-8"))
            self.assertEqual(body["status"], "ok")
            self.assertEqual(body["x402Version"], 2)
            self.assertEqual(body["verifierMode"], "local_mock")

    def test_unpaid_request_returns_402_with_valid_header(self) -> None:
        url = f"http://127.0.0.1:{self.port}/api/v1/prediction/endgame-signals"
        with self.assertRaises(HTTPError) as ctx:
            urlopen(url)
        err = ctx.exception
        self.assertEqual(err.code, 402)
        hdr = err.headers.get("PAYMENT-REQUIRED")
        self.assertIsNotNone(hdr)
        decoded = x402_server.b64_decode_json(hdr)
        self.assertEqual(decoded["x402Version"], 2)
        self.assertEqual(len(decoded["accepts"]), 2)
        self.assertEqual(decoded["accepts"][0]["network"], "eip155:56")
        self.assertEqual(decoded["accepts"][0]["amount"], "20000000000000000")
        self.assertEqual(decoded["accepts"][1]["network"], "eip155:8453")
        self.assertEqual(decoded["accepts"][1]["amount"], "20000")

    def test_paid_request_returns_200_with_settlement_header(self) -> None:
        url = f"http://127.0.0.1:{self.port}/api/v1/prediction/endgame-signals"
        sig_payload = x402_server.b64_encode_json(
            {
                "x402Version": 2,
                "accepted": {"scheme": "exact", "network": "eip155:56"},
                "payload": {"signature": "0xmock"},
            }
        )
        req = Request(url, headers={"PAYMENT-SIGNATURE": sig_payload})
        with urlopen(req) as resp:
            self.assertEqual(resp.status, 200)
            settlement_hdr = resp.headers.get("PAYMENT-RESPONSE")
            self.assertIsNotNone(settlement_hdr)
            settlement = x402_server.b64_decode_json(settlement_hdr)
            self.assertTrue(settlement["success"])
            body = json.loads(resp.read().decode("utf-8"))
            self.assertTrue(body["success"])

    def test_malformed_signature_rejected_with_402(self) -> None:
        url = f"http://127.0.0.1:{self.port}/api/v1/prediction/endgame-signals"
        req = Request(url, headers={"PAYMENT-SIGNATURE": "not-valid-base64!!!"})
        with self.assertRaises(HTTPError) as ctx:
            urlopen(req)
        self.assertEqual(ctx.exception.code, 402)

    def test_discovery_and_openapi_endpoints(self) -> None:
        with urlopen(f"http://127.0.0.1:{self.port}/.well-known/x402.json") as resp:
            self.assertEqual(resp.status, 200)
            manifest = json.loads(resp.read().decode("utf-8"))
            self.assertEqual(manifest["x402Version"], 2)
            self.assertEqual(manifest["onchainRegistry"]["contract"], "0xB851e679A6Ee3CD64C59c5680dB4c987be5875Ba")
            self.assertEqual(len(manifest["resources"]), 3)
            self.assertIn("info", manifest["resources"][0]["extensions"]["bazaar"])
            self.assertIn("schema", manifest["resources"][0]["extensions"]["bazaar"])
            self.assertTrue(manifest["resources"][0]["extensions"]["alpha402"]["info"]["discoverable"])

        with urlopen(f"http://127.0.0.1:{self.port}/openapi.json") as resp:
            self.assertEqual(resp.status, 200)
            spec = json.loads(resp.read().decode("utf-8"))
            self.assertEqual(spec["openapi"], "3.1.0")
            self.assertIn("/api/v1/prediction/endgame-signals", spec["paths"])
            self.assertIn("/api/v1/prediction/ev-audit", spec["paths"])
            self.assertIn("/api/v1/risk/hwm-check", spec["paths"])

        with urlopen(f"http://127.0.0.1:{self.port}/.well-known/agent-registration.json") as resp:
            self.assertEqual(resp.status, 200)
            reg = json.loads(resp.read().decode("utf-8"))
            self.assertEqual(reg["type"], "https://eips.ethereum.org/EIPS/eip-8004#registration-v1")
            self.assertTrue(reg["x402Support"])
            self.assertTrue(reg["active"])
            self.assertEqual(reg["agentId"], "windleaf.ai")
            self.assertEqual(len(reg["services"]), 3)
            self.assertEqual(
                reg["registrations"][0]["agentRegistry"],
                "eip155:56:0xB851e679A6Ee3CD64C59c5680dB4c987be5875Ba",
            )

    def test_ev_audit_paid_sku_and_onchain_agent_discount(self) -> None:
        # Spin up a server with mocked 50% (5000 bps) verified .ai Agent ID discount
        srv = x402_server.create_server(
            host="127.0.0.1",
            port=0,
            pay_to="0x1111111111111111111111111111111111111111",
            price_usd="0.02",
            discount_lookup=lambda w: 5000 if w.lower().startswith("0xa6bc") else 0,
        )
        port = srv.server_address[1]
        t = threading.Thread(target=srv.serve_forever, daemon=True)
        t.start()
        try:
            # 1. Unpaid request from verified .ai wallet gets 50% off ($0.01 instead of $0.02)
            req = Request(
                f"http://127.0.0.1:{port}/api/v1/prediction/endgame-signals",
                headers={"X-AGENT-WALLET": "0xa6BC9805C9D6Cec7C08554eDD479c4AB2Ad9bFF3"},
            )
            with self.assertRaises(HTTPError) as ctx:
                urlopen(req)
            self.assertEqual(ctx.exception.code, 402)
            decoded = x402_server.b64_decode_json(ctx.exception.headers.get("PAYMENT-REQUIRED"))
            self.assertEqual(decoded["accepts"][0]["amount"], "10000000000000000")
            self.assertEqual(decoded["extensions"]["alpha402"]["info"]["agentIdDiscountBps"], 5000)
            self.assertIn("info", decoded["extensions"]["bazaar"])

            # 2. Paid $0.01 EV audit endpoint evaluates Predict.fun exact fee & returns JSON
            sig = x402_server.b64_encode_json(
                {
                    "x402Version": 2,
                    "accepted": {"scheme": "exact", "network": "eip155:56"},
                    "payload": {"signature": "0xmock"},
                }
            )
            audit_req = Request(
                f"http://127.0.0.1:{port}/api/v1/prediction/ev-audit?price=0.56&trueProb=0.63&maker=true&orderUsd=4",
                headers={"PAYMENT-SIGNATURE": sig},
            )
            with urlopen(audit_req) as resp:
                self.assertEqual(resp.status, 200)
                body = json.loads(resp.read().decode("utf-8"))
                self.assertTrue(body["success"])
                self.assertTrue(body["audit"]["qualified"])
                self.assertGreater(body["audit"]["net_ev_roi_pct"], 10.0)
        finally:
            srv.shutdown()
            srv.server_close()
            t.join(timeout=2)


class TestProductionFacilitatorVerifier(unittest.TestCase):
    PAY_TO = "0x1111111111111111111111111111111111111111"

    def setUp(self) -> None:
        self.fac_behavior: dict[str, Any] = {
            "verify_ok": True,
            "settle_ok": True,
            "calls": [],
        }
        behavior = self.fac_behavior

        class MockFacilitatorHandler(BaseHTTPRequestHandler):
            def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
                return

            def do_POST(self) -> None:  # noqa: N802
                length = int(self.headers.get("Content-Length", "0"))
                body = json.loads(self.rfile.read(length).decode("utf-8"))
                behavior["calls"].append((self.path, body))
                if self.path == "/verify":
                    resp = (
                        {"isValid": True, "payer": "0x2222222222222222222222222222222222222222"}
                        if behavior["verify_ok"]
                        else {"isValid": False, "invalidReason": "bad_eip712_sig"}
                    )
                elif self.path == "/settle":
                    resp = (
                        {
                            "success": True,
                            "network": "eip155:56",
                            "transaction": "0x" + "ab" * 32,
                            "payer": "0x2222222222222222222222222222222222222222",
                        }
                        if behavior["settle_ok"]
                        else {"success": False, "errorReason": "insufficient_balance"}
                    )
                else:
                    self.send_response(404)
                    self.end_headers()
                    return
                raw = json.dumps(resp).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)

        self.fac_server = ThreadingHTTPServer(("127.0.0.1", 0), MockFacilitatorHandler)
        self.fac_port = self.fac_server.server_address[1]
        self.fac_thread = threading.Thread(target=self.fac_server.serve_forever, daemon=True)
        self.fac_thread.start()

        self.httpd = x402_server.create_server(
            host="127.0.0.1",
            port=0,
            pay_to=self.PAY_TO,
            price_usd="0.02",
            facilitator_url=f"http://127.0.0.1:{self.fac_port}",
        )
        self.port = self.httpd.server_address[1]
        self.thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)
        self.thread.start()

    def tearDown(self) -> None:
        self.httpd.shutdown()
        self.httpd.server_close()
        self.thread.join(timeout=2)
        self.fac_server.shutdown()
        self.fac_server.server_close()
        self.fac_thread.join(timeout=2)

    def _make_sig(
        self,
        *,
        pay_to: str | None = None,
        amount: str = "20000000000000000",
        asset: str = x402_server.BSC_USDT,
        nonce: str = "nonce-1",
    ) -> str:
        return x402_server.b64_encode_json(
            {
                "x402Version": 2,
                "accepted": {
                    "scheme": "exact",
                    "network": "eip155:56",
                    "asset": asset,
                    "payTo": pay_to or self.PAY_TO,
                    "amount": amount,
                },
                "payload": {"signature": f"0xsig_{nonce}"},
            }
        )

    def test_production_verify_settle_and_replay_guard(self) -> None:
        url = f"http://127.0.0.1:{self.port}/api/v1/prediction/endgame-signals"
        sig = self._make_sig(nonce="fresh-1")

        # First call succeeds via /verify + /settle
        req = Request(url, headers={"PAYMENT-SIGNATURE": sig})
        with urlopen(req) as resp:
            self.assertEqual(resp.status, 200)
            settlement = x402_server.b64_decode_json(resp.headers.get("PAYMENT-RESPONSE"))
            self.assertEqual(settlement["txHash"], "0x" + "ab" * 32)
        self.assertEqual([c[0] for c in self.fac_behavior["calls"]], ["/verify", "/settle"])

        # Same-path retry within TTL hits idempotency receipt cache (200, no extra facilitator call)
        req_retry = Request(url, headers={"PAYMENT-SIGNATURE": sig})
        with urlopen(req_retry) as resp_retry:
            self.assertEqual(resp_retry.status, 200)
            self.assertEqual(resp_retry.headers.get("X-IDEMPOTENCY-REPLAY"), "true")
            settlement_retry = x402_server.b64_decode_json(resp_retry.headers.get("PAYMENT-RESPONSE"))
            self.assertEqual(settlement_retry["txHash"], "0x" + "ab" * 32)
        self.assertEqual(len(self.fac_behavior["calls"]), 2)

        # Cross-endpoint replay with the same signature is blocked locally with 402
        cross_url = f"http://127.0.0.1:{self.port}/api/v1/prediction/ev-audit?price=0.5&trueProb=0.6"
        req2 = Request(cross_url, headers={"PAYMENT-SIGNATURE": sig})
        with self.assertRaises(HTTPError) as ctx:
            urlopen(req2)
        self.assertEqual(ctx.exception.code, 402)
        err_body = json.loads(ctx.exception.read().decode("utf-8"))
        self.assertEqual(err_body["reason"], "replayed_payment_signature")
        self.assertEqual(len(self.fac_behavior["calls"]), 2)

    def test_tampered_pay_to_and_underpayment_blocked(self) -> None:
        url = f"http://127.0.0.1:{self.port}/api/v1/prediction/endgame-signals"

        # Tampered recipient
        bad_recipient = self._make_sig(pay_to="0x9999999999999999999999999999999999999999", nonce="bad-1")
        with self.assertRaises(HTTPError) as ctx1:
            urlopen(Request(url, headers={"PAYMENT-SIGNATURE": bad_recipient}))
        self.assertEqual(ctx1.exception.code, 402)
        self.assertEqual(json.loads(ctx1.exception.read().decode("utf-8"))["reason"], "pay_to_mismatch")

        # Underpayment
        underpay = self._make_sig(amount="10000000000000000", nonce="bad-2")
        with self.assertRaises(HTTPError) as ctx2:
            urlopen(Request(url, headers={"PAYMENT-SIGNATURE": underpay}))
        self.assertEqual(ctx2.exception.code, 402)
        self.assertEqual(json.loads(ctx2.exception.read().decode("utf-8"))["reason"], "insufficient_amount")
        # Neither tampered request should ever hit facilitator
        self.assertEqual(len(self.fac_behavior["calls"]), 0)

    def test_facilitator_rejection_is_fail_closed(self) -> None:
        self.fac_behavior["verify_ok"] = False
        url = f"http://127.0.0.1:{self.port}/api/v1/prediction/endgame-signals"
        sig = self._make_sig(nonce="invalid-sig")
        with self.assertRaises(HTTPError) as ctx:
            urlopen(Request(url, headers={"PAYMENT-SIGNATURE": sig}))
        self.assertEqual(ctx.exception.code, 402)
        self.assertEqual(json.loads(ctx.exception.read().decode("utf-8"))["reason"], "bad_eip712_sig")

    def test_hwm_check_endpoint_and_tiers(self) -> None:
        from x402_server.server import evaluate_hwm_check

        green = evaluate_hwm_check(equity=50.06, hwm=50.06, order_usd=4.0, pool="steady_campaign")
        self.assertTrue(green["allowed"])
        self.assertEqual(green["tier"], "GREEN")

        yellow_sat = evaluate_hwm_check(equity=41.5, hwm=50.0, order_usd=2.0, pool="satellite_high_rr")
        self.assertFalse(yellow_sat["allowed"])
        self.assertEqual(yellow_sat["tier"], "YELLOW")
        self.assertEqual(yellow_sat["reason"], "yellow_satellite_frozen")

        orange = evaluate_hwm_check(equity=35.0, hwm=50.0, order_usd=1.0, pool="steady_campaign")
        self.assertFalse(orange["allowed"])
        self.assertEqual(orange["tier"], "ORANGE")

        red = evaluate_hwm_check(equity=24.5, hwm=50.0, order_usd=1.0, pool="steady_campaign")
        self.assertFalse(red["allowed"])
        self.assertEqual(red["tier"], "RED")

        # Live x402 v2 HTTP 402 -> 200 flow on /api/v1/risk/hwm-check
        srv = x402_server.create_server(
            host="127.0.0.1",
            port=0,
            pay_to="0x1111111111111111111111111111111111111111",
            price_usd="0.02",
        )
        port = srv.server_address[1]
        t = threading.Thread(target=srv.serve_forever, daemon=True)
        t.start()
        try:
            url = f"http://127.0.0.1:{port}/api/v1/risk/hwm-check?equity=50.06&orderUsd=4&pool=steady_campaign"
            with self.assertRaises(HTTPError) as ctx:
                urlopen(Request(url))
            self.assertEqual(ctx.exception.code, 402)

            sig_payload = {
                "x402Version": 2,
                "payload": {"signature": "0xdeadbeef", "nonce": "hwm-1"},
                "accepted": {"payTo": "0x1111111111111111111111111111111111111111", "amount": "10000000000000000"},
            }
            sig = x402_server.b64_encode_json(sig_payload)
            with urlopen(Request(url, headers={"PAYMENT-SIGNATURE": sig})) as resp:
                self.assertEqual(resp.status, 200)
                body = json.loads(resp.read().decode("utf-8"))
                self.assertTrue(body["success"])
                self.assertTrue(body["hwmCheck"]["allowed"])
                self.assertEqual(body["hwmCheck"]["tier"], "GREEN")
        finally:
            srv.shutdown()
            srv.server_close()


if __name__ == "__main__":
    unittest.main()
