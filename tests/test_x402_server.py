import json
import sys
import threading
import unittest
from pathlib import Path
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

    def test_health_endpoint(self) -> None:
        with urlopen(f"http://127.0.0.1:{self.port}/health") as resp:
            self.assertEqual(resp.status, 200)
            body = json.loads(resp.read().decode("utf-8"))
            self.assertEqual(body["status"], "ok")
            self.assertEqual(body["x402Version"], 2)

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


if __name__ == "__main__":
    unittest.main()
