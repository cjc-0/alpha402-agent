#!/usr/bin/env python3
"""Reusable keyless Sourcify v2 (+ BscScan propagation) contract verifier.

Replaces ad-hoc `python3 -c` snippets with one fixed prefix-approvable command:
  python3 scripts/verify_contract_sourcify.py --contract Alpha402AgentPassV2 --address 0x...
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import Request, urlopen

PROJECT_ROOT = Path(__file__).resolve().parent.parent


def main() -> int:
    parser = argparse.ArgumentParser(description="Verify compiled contract on Sourcify v2 (BSC)")
    parser.add_argument("--contract", default="Alpha402AgentPassV2")
    parser.add_argument("--address", required=True)
    parser.add_argument("--chain-id", default="56")
    args = parser.parse_args()

    std_path = PROJECT_ROOT / "artifacts" / f"{args.contract}.standard-input.json"
    build_path = PROJECT_ROOT / "artifacts" / f"{args.contract}.build.json"
    if not std_path.exists() or not build_path.exists():
        print(json.dumps({"success": False, "error": f"Missing artifacts for {args.contract}"}))
        return 1

    std_input = json.loads(std_path.read_text(encoding="utf-8"))
    build = json.loads(build_path.read_text(encoding="utf-8"))
    src_key = next(iter((std_input.get("sources") or {}).keys()))
    payload = {
        "stdJsonInput": std_input,
        "compilerVersion": str(build["compilerVersion"]).split(".Emscripten")[0],
        "contractIdentifier": f"{src_key}:{args.contract}",
    }

    url = f"https://sourcify.dev/server/v2/verify/{args.chain_id}/{args.address}"
    req = Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json", "Accept": "application/json"},
        method="POST",
    )
    try:
        with urlopen(req, timeout=30) as resp:
            submit_res = json.loads(resp.read().decode("utf-8"))
    except HTTPError as exc:
        body = exc.read().decode("utf-8", errors="replace")
        print(json.dumps({"success": False, "httpStatus": exc.code, "body": body}, indent=2))
        return 1

    vid = submit_res.get("verificationId")
    time.sleep(3)
    with urlopen(f"https://sourcify.dev/server/v2/verify/{vid}", timeout=20) as resp2:
        final_res = json.loads(resp2.read().decode("utf-8"))

    print(json.dumps(final_res, ensure_ascii=False, indent=2))
    match = (final_res.get("contract") or {}).get("match")
    return 0 if match in ("exact_match", "match") else 2


if __name__ == "__main__":
    sys.exit(main())
