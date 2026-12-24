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
if (reqHdr.accepts[0].network !== "eip155:8453" || reqHdr.accepts[0].amount !== "10000") throw new Error("discount_mismatch_base");
if (reqHdr.accepts[1].network !== "eip155:56" || reqHdr.accepts[1].amount !== "10000000000000000") throw new Error("discount_mismatch_bsc");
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

const rWk = await handleRequest(new Request("https://alpha402.workers.dev/.well-known/x402"), env, deps);
const wkBody = await rWk.json();
if (rWk.status !== 200 || wkBody.version !== 1 || !Array.isArray(wkBody.resources) || wkBody.resources.length < 5) throw new Error("well_known_x402_failed");

const rOapi = await handleRequest(new Request("https://alpha402.workers.dev/openapi.json"), env, deps);
const oapiBody = await rOapi.json();
if (rOapi.status !== 200 || !oapiBody.paths?.["/api/v1/token/safety-check"]?.get?.["x-payment-info"] || !oapiBody.paths?.["/api/v1/prediction/live-spreads"]?.get?.responses?.["402"]) throw new Error("openapi_x_payment_info_failed");

const mockFetch = async (u) => {{
  const s = String(u);
  if (s.includes("gopluslabs.io")) {{
    return new Response(JSON.stringify({{ result: {{ "0x833589fcd6edb6e08f4c7c32d4f71b54bda02913": {{ token_name: "USD Coin", token_symbol: "USDC", buy_tax: "0", sell_tax: "0", is_honeypot: "0", is_open_source: "1", holder_count: "100000" }} }} }}), {{ status: 200 }});
  }}
  if (s.includes("dexscreener.com")) {{
    return new Response(JSON.stringify({{ pairs: [{{ dexId: "uniswap", pairAddress: "0xpair", priceUsd: "1.0", liquidity: {{ usd: 5000000 }}, volume: {{ h24: 1200000 }} }}] }}), {{ status: 200 }});
  }}
  if (s.includes("gamma-api.polymarket.com")) {{
    return new Response(JSON.stringify([{{ title: "NBA", tags: [{{ slug: "nba" }}], markets: [{{ active: true, closed: false, question: "Spurs win?", slug: "spurs-win", volume24hr: 90000, liquidityNum: 40000, outcomes: "[\\"Yes\\",\\"No\\"]", outcomePrices: "[\\"0.85\\",\\"0.16\\"]" }}] }}]), {{ status: 200 }});
  }}
  return new Response("{{}}", {{ status: 404 }});
}};

const rSafe402 = await handleRequest(new Request("https://alpha402.workers.dev/api/v1/token/safety-check?chain=base&address=0x833589fCD6eDb6E08f4c7C32D4f71b54bdA02913"), env, {{ ...deps, fetchImpl: mockFetch }});
if (rSafe402.status !== 402) throw new Error("safety_expected_402");
const safeReqHdr = JSON.parse(atob(rSafe402.headers.get("PAYMENT-REQUIRED")));
if (!safeReqHdr.accepts.some((a) => a.network === "eip155:8453" && a.amount === "10000")) throw new Error("safety_base_usdc_missing");

const rSafePaid = await handleRequest(
  new Request("https://alpha402.workers.dev/api/v1/token/safety-check?chain=base&address=0x833589fCD6eDb6E08f4c7C32D4f71b54bdA02913", {{ headers: {{ "PAYMENT-SIGNATURE": sig }} }}),
  env,
  {{ ...deps, fetchImpl: mockFetch }}
);
const safeBody = await rSafePaid.json();
if (rSafePaid.status !== 200 || safeBody.verdict !== "SAFE" || safeBody.tokenSymbol !== "USDC") throw new Error("safety_paid_failed");

const rSpreadPaid = await handleRequest(
  new Request("https://alpha402.workers.dev/api/v1/prediction/live-spreads?category=nba&limit=5", {{ headers: {{ "PAYMENT-SIGNATURE": sig }} }}),
  env,
  {{ ...deps, fetchImpl: mockFetch }}
);
const spreadBody = await rSpreadPaid.json();
if (rSpreadPaid.status !== 200 || spreadBody.count !== 1 || spreadBody.highConfidenceCount !== 1) throw new Error("spread_paid_failed");

const rMcpGet = await handleRequest(new Request("https://alpha402.workers.dev/mcp"), env, deps);
const mcpGetBody = await rMcpGet.json();
if (rMcpGet.status !== 200 || mcpGetBody.transport !== "streamable-http" || mcpGetBody.tools.length !== 4) throw new Error("mcp_get_failed");

const rMcpInit = await handleRequest(
  new Request("https://alpha402.workers.dev/mcp", {{ method: "POST", headers: {{ "Content-Type": "application/json" }}, body: JSON.stringify({{ jsonrpc: "2.0", id: 1, method: "initialize", params: {{}} }}) }}),
  env,
  deps
);
const mcpInitBody = await rMcpInit.json();
if (rMcpInit.status !== 200 || mcpInitBody.result?.protocolVersion !== "2025-03-26") throw new Error("mcp_init_failed");

const rMcpFree = await handleRequest(
  new Request("https://alpha402.workers.dev/mcp", {{ method: "POST", headers: {{ "Content-Type": "application/json" }}, body: JSON.stringify({{ jsonrpc: "2.0", id: 2, method: "tools/call", params: {{ name: "ev_audit", arguments: {{ price: 0.56, trueProb: 0.63, maker: true, orderUsd: 10 }} }} }}) }}),
  env,
  deps
);
const mcpFreeBody = await rMcpFree.json();
if (rMcpFree.status !== 200 || !mcpFreeBody.result?.structuredContent?.qualified) throw new Error("mcp_free_tool_failed");

const rMcp402 = await handleRequest(
  new Request("https://alpha402.workers.dev/mcp", {{ method: "POST", headers: {{ "Content-Type": "application/json" }}, body: JSON.stringify({{ jsonrpc: "2.0", id: 3, method: "tools/call", params: {{ name: "token_safety_check", arguments: {{ chain: "base", address: "0x833589fCD6eDb6E08f4c7C32D4f71b54bdA02913" }} }} }}) }}),
  env,
  {{ ...deps, fetchImpl: mockFetch }}
);
if (rMcp402.status !== 402 || !rMcp402.headers.get("PAYMENT-REQUIRED")) throw new Error("mcp_paid_402_failed");

const rMcpPaid = await handleRequest(
  new Request("https://alpha402.workers.dev/mcp", {{ method: "POST", headers: {{ "Content-Type": "application/json", "PAYMENT-SIGNATURE": sig }}, body: JSON.stringify({{ jsonrpc: "2.0", id: 4, method: "tools/call", params: {{ name: "token_safety_check", arguments: {{ chain: "base", address: "0x833589fCD6eDb6E08f4c7C32D4f71b54bdA02913" }} }} }}) }}),
  env,
  {{ ...deps, fetchImpl: mockFetch }}
);
const mcpPaidBody = await rMcpPaid.json();
if (rMcpPaid.status !== 200 || mcpPaidBody.result?.structuredContent?.verdict !== "SAFE" || !rMcpPaid.headers.get("PAYMENT-RESPONSE")) throw new Error("mcp_paid_200_failed");

// Secret-gated FiatDock gateway bypass (/mcp-fd/<FIATDOCK_GW_SECRET>)
const rFdUnset = await handleRequest(
  new Request("https://alpha402.workers.dev/mcp-fd/test-secret", {{ method: "POST", headers: {{ "Content-Type": "application/json" }}, body: JSON.stringify({{ jsonrpc: "2.0", id: 5, method: "tools/list" }}) }}),
  env,
  deps
);
if (rFdUnset.status !== 404) throw new Error("mcp_fd_unset_should_404");

const fdEnv = {{ ...env, FIATDOCK_GW_SECRET: "fd_gw_secret_123456" }};
const rFdWrong = await handleRequest(
  new Request("https://alpha402.workers.dev/mcp-fd/wrong-secret", {{ method: "POST", headers: {{ "Content-Type": "application/json" }}, body: JSON.stringify({{ jsonrpc: "2.0", id: 6, method: "tools/list" }}) }}),
  fdEnv,
  deps
);
if (rFdWrong.status !== 404) throw new Error("mcp_fd_wrong_should_404");

const rFdGet = await handleRequest(new Request("https://alpha402.workers.dev/mcp-fd/fd_gw_secret_123456"), fdEnv, deps);
const fdGetBody = await rFdGet.json();
if (rFdGet.status !== 200 || fdGetBody.gatewayMode !== "fiatdock-prepaid" || fdGetBody.endpoint.includes("fd_gw_secret_123456")) throw new Error("mcp_fd_get_failed");

const rFdSafe = await handleRequest(
  new Request("https://alpha402.workers.dev/mcp-fd/fd_gw_secret_123456", {{ method: "POST", headers: {{ "Content-Type": "application/json" }}, body: JSON.stringify({{ jsonrpc: "2.0", id: 7, method: "tools/call", params: {{ name: "token_safety_check", arguments: {{ chain: "base", address: "0x833589fCD6eDb6E08f4c7C32D4f71b54bdA02913" }} }} }}) }}),
  fdEnv,
  {{ ...deps, fetchImpl: mockFetch }}
);
const fdSafeBody = await rFdSafe.json();
if (rFdSafe.status !== 200 || fdSafeBody.result?.structuredContent?.verdict !== "SAFE" || rFdSafe.headers.get("X-FiatDock-Gateway") !== "verified") throw new Error("mcp_fd_safe_failed");

const rFdSpread = await handleRequest(
  new Request("https://alpha402.workers.dev/mcp-fd/fd_gw_secret_123456", {{ method: "POST", headers: {{ "Content-Type": "application/json" }}, body: JSON.stringify({{ jsonrpc: "2.0", id: 8, method: "tools/call", params: {{ name: "live_prediction_spreads", arguments: {{ category: "nba", limit: 5 }} }} }}) }}),
  fdEnv,
  {{ ...deps, fetchImpl: mockFetch }}
);
const fdSpreadBody = await rFdSpread.json();
if (rFdSpread.status !== 200 || fdSpreadBody.result?.structuredContent?.count !== 1) throw new Error("mcp_fd_spread_failed");

const rFdBadAddr = await handleRequest(
  new Request("https://alpha402.workers.dev/mcp-fd/fd_gw_secret_123456", {{ method: "POST", headers: {{ "Content-Type": "application/json" }}, body: JSON.stringify({{ jsonrpc: "2.0", id: 9, method: "tools/call", params: {{ name: "token_safety_check", arguments: {{ chain: "base", address: "not-an-address" }} }} }}) }}),
  fdEnv,
  {{ ...deps, fetchImpl: mockFetch }}
);
const fdBadAddrBody = await rFdBadAddr.json();
if (rFdBadAddr.status !== 200 || fdBadAddrBody.result?.isError !== true) throw new Error("mcp_fd_is_error_failed");

console.log(JSON.stringify({{ ok: true, discountAmountBase: reqHdr.accepts[0].amount, discountAmountBsc: reqHdr.accepts[1].amount, roi: auditBody.audit.net_ev_roi_pct, hwmReason: hwmBody.hwmCheck.reason, safetyVerdict: safeBody.verdict, spreadCount: spreadBody.count, mcpTools: mcpGetBody.tools.length }}));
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
        self.assertEqual(res["discountAmountBase"], "10000")
        self.assertEqual(res["discountAmountBsc"], "10000000000000000")
        self.assertGreater(res["roi"], 10.0)


if __name__ == "__main__":
    unittest.main()
