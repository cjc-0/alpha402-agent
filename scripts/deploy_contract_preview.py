#!/usr/bin/env python3
"""Safe read-only preview helper for deploying Alpha402AgentPass.sol via `baw contract-call preview`.

Strictly enforces AGENTS.md Section 5.4 & external-sign.md:
1. Checks `baw wallet settings --json` first (`devMode.enabled` & `devMode.balanceExceeded`).
2. Loads CREATE2 deployer & calldata from `artifacts/Alpha402AgentPass.build.json`.
3. Runs `baw contract-call preview` ONLY (NEVER calls `execute` automatically).
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from pathlib import Path
from typing import Any

PROJECT_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_WALLET = "0xa6BC9805C9D6Cec7C08554eDD479c4AB2Ad9bFF3"


def run_baw(args: list[str]) -> dict[str, Any]:
    proc = subprocess.run(
        ["baw", *args, "--json"],
        capture_output=True,
        text=True,
        timeout=45,
        check=False,
    )
    raw = proc.stdout.strip() or proc.stderr.strip()
    try:
        return json.loads(raw)
    except json.JSONDecodeError:
        return {"success": False, "raw": raw, "returncode": proc.returncode}


def main() -> int:
    parser = argparse.ArgumentParser(description="Safe read-only contract-call preview helper")
    parser.add_argument(
        "--contract",
        default="Alpha402AgentPassV2",
        help="Compiled contract name under artifacts/<name>.build.json",
    )
    args = parser.parse_args()
    build_path = PROJECT_ROOT / "artifacts" / f"{args.contract}.build.json"

    if not build_path.exists():
        print(
            json.dumps(
                {
                    "success": False,
                    "error": f"Missing build artifact: {build_path}. Run scripts/compile_contract.mjs {args.contract} first.",
                },
                ensure_ascii=False,
                indent=2,
            )
        )
        return 1

    # Step 1: Check Developer Mode status before previewing
    settings = run_baw(["wallet", "settings"])
    if not settings.get("success"):
        print(json.dumps({"success": False, "stage": "wallet_settings", "response": settings}, ensure_ascii=False, indent=2))
        return 1

    dev_mode = (settings.get("data") or {}).get("devMode") or {}
    if not dev_mode.get("enabled"):
        print(
            json.dumps(
                {
                    "success": False,
                    "stage": "dev_mode_check",
                    "error": "Developer Mode is OFF. Enable in Binance App: Agentic Wallet -> Settings -> Developer Mode.",
                    "devMode": {
                        "enabled": dev_mode.get("enabled", False),
                        "balanceExceeded": dev_mode.get("balanceExceeded", False),
                        "expiresAt": dev_mode.get("expiresAt"),
                    },
                },
                ensure_ascii=False,
                indent=2,
            )
        )
        return 2

    if dev_mode.get("balanceExceeded"):
        print(
            json.dumps(
                {
                    "success": False,
                    "stage": "dev_mode_check",
                    "error": "Developer Mode balanceExceeded=true (error 351804 risk). Aborting preview.",
                },
                ensure_ascii=False,
                indent=2,
            )
        )
        return 3

    # Step 2: Load compiled CREATE2 payload
    build = json.loads(build_path.read_text(encoding="utf-8"))
    deployer = build["create2Deployer"]
    calldata = build["create2Calldata"]

    # Step 3: Run preview ONLY (never execute)
    preview = run_baw(
        [
            "contract-call",
            "preview",
            "--binanceChainId",
            "56",
            "--from",
            DEFAULT_WALLET,
            "--to",
            deployer,
            "--value",
            "0",
            "--inputData",
            calldata,
        ]
    )
    print(
        json.dumps(
            {
                "stage": "contract_call_preview",
                "create2Deployer": deployer,
                "bytecodeBytes": build.get("bytecodeBytes"),
                "preview": preview,
            },
            ensure_ascii=False,
            indent=2,
        )
    )
    return 0 if preview.get("success") else 4


if __name__ == "__main__":
    sys.exit(main())
