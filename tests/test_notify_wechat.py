import json
import sys
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
import notify_wechat  # noqa: E402


class TestNotifyWeChat(unittest.TestCase):
    def test_unconfigured_returns_clean_error(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            res = notify_wechat.send_wechat_notification(
                title="Test",
                message="Hello",
                config_path=Path(tmpdir) / "missing.json",
            )
            self.assertFalse(res["success"])
            self.assertFalse(res["configured"])

    def test_webhook_post_success(self) -> None:
        received: list[dict] = []

        class MockN8N(BaseHTTPRequestHandler):
            def do_POST(self) -> None:  # noqa: N802
                length = int(self.headers.get("Content-Length", "0"))
                body = json.loads(self.rfile.read(length).decode("utf-8"))
                received.append(body)
                self.send_response(200)
                self.end_headers()
                self.wfile.write(b'{"ok":true}')

            def log_message(self, format: str, *args) -> None:  # noqa: A002
                return

        srv = HTTPServer(("127.0.0.1", 0), MockN8N)
        port = srv.server_address[1]
        t = threading.Thread(target=srv.serve_forever, daemon=True)
        t.start()
        try:
            with tempfile.TemporaryDirectory() as tmpdir:
                cfg_path = Path(tmpdir) / "notify.local.json"
                cfg_path.write_text(
                    json.dumps(
                        {
                            "webhook_url": f"http://127.0.0.1:{port}/webhook/wechat",
                            "method": "POST",
                            "payload_template": {
                                "title": "{title}",
                                "content": "{message}",
                                "level": "{level}",
                            },
                        }
                    ),
                    encoding="utf-8",
                )
                res = notify_wechat.send_wechat_notification(
                    title="Alert",
                    message="Need QR scan",
                    level="ACTION_REQUIRED",
                    config_path=cfg_path,
                )
                self.assertTrue(res["success"])
                self.assertEqual(res["status_code"], 200)
                self.assertEqual(len(received), 1)
                self.assertEqual(received[0]["title"], "Alert")
                self.assertEqual(received[0]["content"], "Need QR scan")
        finally:
            srv.shutdown()
            srv.server_close()
            t.join(timeout=2)


if __name__ == "__main__":
    unittest.main()
