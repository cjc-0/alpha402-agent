"""Unit tests verifying Cloudflare Worker x402 v2 / B402 parity via Node.js >=22."""

from __future__ import annotations

import json
import subprocess
import unittest
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
WORKER_PATH = PROJECT_ROOT / "src" / "x402_server" / "cloudflare" / "worker.js"


class TestCloudflareWorker(unittest.TestCase):
    def test_worker_endpoints_402_discount_and_ev_audit(self) -> None:
        script = f"""
import {{ handleRequest }} from {json.dumps(WORKER_PATH.as_uri())};

const env = {{
  ALPHA402_AGENT_ID: "windleaf.ai",
  X402_PAY_TO: "0xa6BC9805C9D6Cec7C08554eDD479c4AB2Ad9bFF3",
  X402_FACILITATOR_URL: "",
}};
const deps = {{
  ledgerSnapshot: {{ high_water_mark: 50.06, pools: {{ a: 50.06 }} }},
  signalsSnapshot: {{ scanned_at: "2026-11-26T16:00:00Z", signals: [{{ tokenId: "t1", orderbook_eval: {{ qualified: true }} }}] }},
  passStats: {{ totalAgents: 7, totalSignals: 3 }},
  discountLookup: async (w) => (w.toLowerCase().startsWith("0xa6bc") ? 5000 : 0),
}};

const rRoot = await handleRequest(new Request("https://alpha402.workers.dev/"), env, deps);
const html = await rRoot.text();
if (rRoot.status !== 200 || !html.includes("AgentGuard Alpha402") || !html.includes("7 agents") || !html.includes("registerInWallet") || !html.includes("0xfec0176655a3913a5cc2bb0400119f25283de1cbe0a178ef1b3d45e7ed7148ea")) throw new Error("root_failed");

const rHealth = await handleRequest(new Request("https://alpha402.workers.dev/health"), env, deps);
const health = await rHealth.json();
if (health.runtime !== "cloudflare-workers" || health.onchainStats?.totalAgents !== 7) throw new Error("health_failed");

const r402 = await handleRequest(
  new Request("https://alpha402.workers.dev/api/v1/prediction/endgame-signals", {{
    headers: {{ "X-AGENT-WALLET": "0xa6BC9805C9D6Cec7C08554eDD479c4AB2Ad9bFF3" }},
  }}),
  env,
  deps
);
if (r402.status !== 402) throw new Error("expected_402");
const reqHdr = JSON.parse(atob(r402.headers.get("PAYMENT-REQUIRED")));
if (reqHdr.accepts[0].amount !== "10000000000000000") throw new Error("discount_mismatch");
if (!reqHdr.extensions.bazaar.info || !reqHdr.extensions.bazaar.schema) throw new Error("bazaar_schema_missing");
if (!reqHdr.extensions.alpha402.info?.discoverable || !reqHdr.extensions.alpha402.schema) throw new Error("alpha402_ext_missing");

const sig = btoa(JSON.stringify({{ x402Version: 2, accepted: {{ scheme: "exact", network: "eip155:56" }}, payload: {{ signature: "0xok" }} }}));
const rAudit = await handleRequest(
  new Request("https://alpha402.workers.dev/api/v1/prediction/ev-audit?price=0.56&trueProb=0.63&maker=true&orderUsd=4", {{
    headers: {{ "PAYMENT-SIGNATURE": sig }},
  }}),
  env,
  deps
);
const auditBody = await rAudit.json();
if (rAudit.status !== 200 || !auditBody.audit.qualified) throw new Error("audit_failed");

const rPaidSig = await handleRequest(
  new Request("https://alpha402.workers.dev/api/v1/prediction/endgame-signals", {{
    headers: {{ "PAYMENT-SIGNATURE": sig }},
  }}),
  env,
  deps
);
const paidSigBody = await rPaidSig.json();
if (rPaidSig.status !== 200 || !Array.isArray(paidSigBody.monotonicitySignals) || !Array.isArray(paidSigBody.rebalanceSignals) || !Array.isArray(paidSigBody.crossVenueSignals)) throw new Error("paid_sig_failed");

const rHwm = await handleRequest(
  new Request("https://alpha402.workers.dev/api/v1/risk/hwm-check?equity=41.5&hwm=50&orderUsd=2&pool=satellite_high_rr", {{
    headers: {{ "PAYMENT-SIGNATURE": sig }},
  }}),
  env,
  deps
);
const hwmBody = await rHwm.json();
if (rHwm.status !== 200 || hwmBody.hwmCheck.tier !== "YELLOW" || hwmBody.hwmCheck.allowed !== false) throw new Error("hwm_check_failed");

const rReg = await handleRequest(new Request("https://alpha402.workers.dev/.well-known/agent-registration.json"), env, deps);
const regBody = await rReg.json();
if (rReg.status !== 200 || regBody.type !== "https://eips.ethereum.org/EIPS/eip-8004#registration-v1" || !regBody.x402Support || regBody.registrations?.[0]?.agentId !== "windleaf.ai") throw new Error("erc8004_reg_failed");

console.log(JSON.stringify({{ ok: true, discountAmount: reqHdr.accepts[0].amount, roi: auditBody.audit.net_ev_roi_pct, hwmReason: hwmBody.hwmCheck.reason }}));
"""
        proc = subprocess.run(
            ["node", "--input-type=module", "-e", script],
            capture_output=True,
            text=True,
            timeout=15,
            check=False,
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        res = json.loads(proc.stdout)
        self.assertTrue(res["ok"])
        self.assertEqual(res["discountAmount"], "10000000000000000")
        self.assertGreater(res["roi"], 10.0)


if __name__ == "__main__":
    unittest.main()
