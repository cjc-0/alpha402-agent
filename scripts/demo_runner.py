#!/usr/bin/env python3
"""90-Second Hackathon Demo Orchestrator for AgentGuard Alpha402.

Prints a clean, judge-ready terminal walkthrough covering:
1. Live 50U SSOT Ledger & Dynamic HWM Circuit Breakers
2. Exact Predict.fun Net EV Gate (rejecting steamroller traps vs approving +EV)
3. Live x402 v2 Production API & On-Chain .ai 75% Discount Verification
4. Verifiable BNB Chain Mainnet Proofs (V2 Contract, Registration, Signal Hash, Live x402 Settlement)
"""

from __future__ import annotations

import base64
import json
import subprocess
import sys
from decimal import Decimal
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import Request, urlopen

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT / "src" / "prediction_scanner"))

from pricing import evaluate_ev_gate  # noqa: E402

LIVE_API = "https://api.windleaf.eu.cc"
WALLET = "0xa6BC9805C9D6Cec7C08554eDD479c4AB2Ad9bFF3"


def banner(title: str) -> None:
    print(f"\n{'=' * 72}\n  {title}\n{'=' * 72}")


def main() -> int:
    banner("ACT 1 · 50U Autonomous Capital Governance & Dynamic HWM Ledger")
    proc = subprocess.run(
        [sys.executable, str(PROJECT_ROOT / "scripts" / "ledger_cli.py"), "status"],
        capture_output=True,
        text=True,
        check=False,
    )
    print(proc.stdout.strip())

    banner("ACT 2 · Predict.fun Exact Fee r*min(p,1-p) & Net EV Trap Rejection")
    trap = evaluate_ev_gate(true_prob_lb=Decimal("0.95"), exec_price=Decimal("0.969"), fee_rate_bps=200)
    good = evaluate_ev_gate(true_prob_lb=Decimal("0.63"), exec_price=Decimal("0.56"), fee_rate_bps=200, is_maker=True)
    print("  [Steamroller Trap 0.969 ask, 0.95 prob] ->", json.dumps(trap))
    print("  [Verified +EV Maker 0.56 bid, 0.63 prob] ->", json.dumps(good))

    banner("ACT 3 · Live x402 v2 Edge API + On-Chain 75% .ai Agent ID Discount")
    req = Request(
        f"{LIVE_API}/api/v1/prediction/ev-audit?price=0.95&trueProb=0.98",
        headers={"User-Agent": "AgentGuard-Alpha402/1.0", "X-Agent-Wallet": WALLET},
    )
    try:
        urlopen(req, timeout=10)
    except HTTPError as err:
        hdr = err.headers.get("PAYMENT-REQUIRED")
        if hdr:
            decoded = json.loads(base64.b64decode(hdr).decode("utf-8"))
            print(f"  HTTP {err.code} Payment Required (Bazaar v2 compliant)")
            print(f"  .ai Discount: {decoded['extensions']['alpha402']['info']['agentIdDiscountBps']} bps (75% off)")
            print(f"  BSC USDT Price: {int(decoded['accepts'][0]['amount']) / 1e18:.4f} USDT (down from $0.0100)")
    except Exception as exc:
        print(f"  (Offline mode: skipped live HTTP 402 check: {exc})")

    banner("ACT 4 · Verifiable BNB Chain Mainnet Proofs (BscScan & Sourcify)")
    proofs = {
        "Alpha402AgentPassV2 (Sourcify #60011563)": "https://bscscan.com/address/0xB851e679A6Ee3CD64C59c5680dB4c987be5875Ba",
        "windleaf.ai Registration Tx": "https://bscscan.com/tx/0x22b38891a23d21bf93d2c3c3a76a48367197c8154cae597aa2bb9e4592fb03b6",
        "Signal #1 Commit Tx": "https://bscscan.com/tx/0xa107ca66e21896f248f71592589b781ec5874b1810198c88079cccd8932dc36d",
        "Live Mainnet x402 v2 Settlement Tx": "https://bscscan.com/tx/0xfec0176655a3913a5cc2bb0400119f25283de1cbe0a178ef1b3d45e7ed7148ea",
        "Live Judge Workbench": LIVE_API,
    }
    for k, v in proofs.items():
        print(f"  - {k}: {v}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
