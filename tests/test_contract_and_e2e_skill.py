import json
import re
import subprocess
import sys
import threading
import unittest
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT / "src" / "x402_server"))
import server as x402_server  # noqa: E402


class TestContractSecuritySpec(unittest.TestCase):
    def setUp(self) -> None:
        self.sol = (PROJECT_ROOT / "src" / "contracts" / "Alpha402AgentPass.sol").read_text(
            encoding="utf-8"
        )

    def test_zero_custody_and_no_dangerous_opcodes(self) -> None:
        forbidden = [
            r"\bpayable\b",
            r"\bselfdestruct\b",
            r"\bdelegatecall\b",
            r"\btx\.origin\b",
            r"\breceive\s*\(",
            r"\bfallback\s*\(",
        ]
        for pattern in forbidden:
            self.assertIsNone(
                re.search(pattern, self.sol),
                f"Forbidden pattern found in Alpha402AgentPass.sol: {pattern}",
            )

    def test_required_agent_id_interface_present(self) -> None:
        for symbol in (
            "pragma solidity ^0.8.24;",
            "function registerAgent(string calldata agentId) external",
            "function checkIn() external",
            "function commitSignal(bytes32 signalHash, int32 expectedEvBps) external",
            "function isActiveAgent(address wallet) external view returns (bool)",
            "InvalidAgentIdSuffix",
            "AgentIdAlreadyClaimed",
        ):
            self.assertIn(symbol, self.sol)

    def test_v2_contract_enforces_official_agent_id_nft_and_zero_custody(self) -> None:
        v2_sol = (PROJECT_ROOT / "src" / "contracts" / "Alpha402AgentPassV2.sol").read_text(
            encoding="utf-8"
        )
        for symbol in (
            "0x60B9262456dE011F7d15a54CdD8c48bAaa8B022F",
            "modifier onlyVerifiedAgentIdHolder()",
            "balanceOf(msg.sender) == 0",
            "function getAgentDiscountBps(address wallet) external view returns (uint16)",
            "function isVerifiedAgent(address wallet) public view returns (bool)",
            "function _toLower(string calldata raw)",
        ):
            self.assertIn(symbol, v2_sol)
        for pattern in (
            r"\bpayable\b",
            r"\bselfdestruct\b",
            r"\bdelegatecall\b",
            r"\btx\.origin\b",
            r"\breceive\s*\(",
            r"\bfallback\s*\(",
        ):
            self.assertIsNone(
                re.search(pattern, v2_sol),
                f"Forbidden pattern found in Alpha402AgentPassV2.sol: {pattern}",
            )


class TestNodeSkillEndToEndWithX402Server(unittest.TestCase):
    def setUp(self) -> None:
        self.httpd = x402_server.create_server(
            host="127.0.0.1",
            port=0,
            pay_to="0xa6BC9805C9D6Cec7C08554eDD479c4AB2Ad9bFF3",
            price_usd="0.02",
        )
        self.port = self.httpd.server_address[1]
        self.thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)
        self.thread.start()
        self.cli = str(PROJECT_ROOT / "src" / "agent_skill" / "scripts" / "alpha402_cli.mjs")

    def tearDown(self) -> None:
        self.httpd.shutdown()
        self.httpd.server_close()
        self.thread.join(timeout=2)

    def test_cli_402_then_paid_200_roundtrip(self) -> None:
        url = f"http://127.0.0.1:{self.port}/api/v1/prediction/endgame-signals"
        # 1) Unpaid call via Node skill CLI -> HTTP 402 + PAYMENT-REQUIRED
        p1 = subprocess.run(
            ["node", self.cli, "fetch", "--url", url],
            capture_output=True,
            text=True,
            timeout=10,
            check=False,
        )
        self.assertEqual(p1.returncode, 0, p1.stderr)
        res1 = json.loads(p1.stdout)
        self.assertEqual(res1["status"], 402)
        self.assertIsNotNone(res1["paymentRequiredHeader"])

        # 2) Paid replay via Node skill CLI -> HTTP 200 + PAYMENT-RESPONSE
        sig = x402_server.b64_encode_json(
            {
                "x402Version": 2,
                "accepted": {"scheme": "exact", "network": "eip155:56"},
                "payload": {"signature": "0xdeadbeef"},
            }
        )
        p2 = subprocess.run(
            ["node", self.cli, "fetch", "--url", url, "--signature", sig],
            capture_output=True,
            text=True,
            timeout=10,
            check=False,
        )
        self.assertEqual(p2.returncode, 0, p2.stderr)
        res2 = json.loads(p2.stdout)
        self.assertEqual(res2["status"], 200)
        self.assertIsNotNone(res2["paymentResponseHeader"])
        self.assertTrue(res2["body"]["success"])

    def test_cli_pass_calldata_and_ev_audit_sku(self) -> None:
        # 1) registerAgent("windleaf.ai") ABI calldata starts with 0x2d2a9585 + offset 0x20 + len 0x0b
        p_reg = subprocess.run(
            ["node", self.cli, "pass-calldata", "--action", "register", "--agent-id", "Windleaf.AI"],
            capture_output=True,
            text=True,
            timeout=10,
            check=False,
        )
        self.assertEqual(p_reg.returncode, 0, p_reg.stderr)
        reg = json.loads(p_reg.stdout)
        self.assertTrue(reg["success"])
        self.assertTrue(reg["inputData"].startswith("0x2d2a9585" + "0" * 62 + "20" + "0" * 62 + "0b"))
        self.assertIn("--value 0", reg["bawPreviewCommand"])

        # 2) checkIn() calldata is exact 4-byte selector 0x183ff085
        p_ci = subprocess.run(
            ["node", self.cli, "pass-calldata", "--action", "checkin"],
            capture_output=True,
            text=True,
            timeout=10,
            check=False,
        )
        self.assertEqual(p_ci.returncode, 0, p_ci.stderr)
        ci = json.loads(p_ci.stdout)
        self.assertEqual(ci["inputData"], "0x183ff085")

        # 3) audit command returns 402 unpaid then 200 paid with exact Predict.fun EV audit JSON
        base_url = f"http://127.0.0.1:{self.port}"
        sig = x402_server.b64_encode_json(
            {
                "x402Version": 2,
                "accepted": {"scheme": "exact", "network": "eip155:56"},
                "payload": {"signature": "0xaudit"},
            }
        )
        p_aud = subprocess.run(
            [
                "node",
                self.cli,
                "audit",
                "--base-url",
                base_url,
                "--price",
                "0.56",
                "--true-prob",
                "0.63",
                "--maker",
                "true",
                "--order-usd",
                "4",
                "--signature",
                sig,
            ],
            capture_output=True,
            text=True,
            timeout=10,
            check=False,
        )
        self.assertEqual(p_aud.returncode, 0, p_aud.stderr)
        aud = json.loads(p_aud.stdout)
        self.assertEqual(aud["status"], 200)
        self.assertTrue(aud["body"]["audit"]["qualified"])


if __name__ == "__main__":
    unittest.main()
