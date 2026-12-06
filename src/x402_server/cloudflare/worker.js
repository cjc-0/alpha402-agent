/**
 * AgentGuard Alpha402 — Zero-Dependency Cloudflare Worker (x402 v2 / B402 Edge API)
 *
 * Features:
 * - Zero cold-start, 100% isolated from the local wallet machine.
 * - Live HTTP 402 v2 pay-per-call endpoints:
 *     GET /api/v1/prediction/endgame-signals ($0.02; 50%-75% off for verified .ai Pass)
 *     GET /api/v1/prediction/ev-audit        ($0.01; exact Predict.fun r*min(p,1-p) Net EV audit)
 * - Fail-closed Facilitator /verify + /settle with strict payTo/asset/amount check.
 * - On-chain BSC Agent ID discount via Alpha402AgentPassV2.getAgentDiscountBps(address) (0xf6a13b9a).
 * - Coinbase x402 Bazaar discovery metadata (/.well-known/x402.json, /openapi.json).
 * - Interactive Judge Workbench on GET / with live HTTP 402 decoder & Net EV Trap calculator.
 */

export const BSC_USDT = "0x55d398326f99059fF775485246999027B3197955";
export const BASE_USDC = "0x833589fCD6eDb6E08f4c7C32D4f71b54bdA02913";
export const BINANCE_AGENT_ID_ERC721 = "0x60B9262456dE011F7d15a54CdD8c48bAaa8B022F";
const DISCOUNT_SELECTOR = "0xf6a13b9a"; // getAgentDiscountBps(address)
const TOTAL_AGENTS_SELECTOR = "0xc5053712"; // totalAgents()
const TOTAL_SIGNALS_SELECTOR = "0x1ab18dfd"; // totalSignals()

const seenSignatures = new Map(); // Per-isolate replay guard
const receiptCache = new Map(); // Per-isolate short-TTL (300s) idempotency receipt cache
const RECEIPT_TTL_MS = 300_000;

function getCachedReceipt(cacheKey, now = Date.now()) {
  for (const [k, entry] of receiptCache.entries()) {
    if (entry.expiresAt <= now) receiptCache.delete(k);
  }
  return receiptCache.get(cacheKey) || null;
}

function setCachedReceipt(cacheKey, body, settlementHdr, now = Date.now()) {
  receiptCache.set(cacheKey, {
    expiresAt: now + RECEIPT_TTL_MS,
    body,
    settlementHdr,
  });
}

function b64EncodeJson(obj) {
  const bytes = new TextEncoder().encode(JSON.stringify(obj));
  let bin = "";
  for (const b of bytes) bin += String.fromCharCode(b);
  return btoa(bin);
}

function b64DecodeJson(token) {
  const bin = atob(token);
  const bytes = Uint8Array.from(bin, (c) => c.charCodeAt(0));
  return JSON.parse(new TextDecoder().decode(bytes));
}

function applyDiscountUsd(basePriceStr, discountBps) {
  const base = Number(basePriceStr);
  if (!Number.isFinite(base) || base <= 0) return "0.02";
  if (!discountBps || discountBps <= 0 || discountBps >= 10000) return base.toFixed(4).replace(/\.?0+$/, "");
  const discounted = (base * (10000 - discountBps)) / 10000;
  return discounted.toFixed(4).replace(/\.?0+$/, "");
}

function usdToAtomic(priceStr, decimals) {
  const [intPart, fracPart = ""] = String(priceStr).split(".");
  const paddedFrac = (fracPart + "0".repeat(decimals)).slice(0, decimals);
  return (BigInt(intPart || "0") * 10n ** BigInt(decimals) + BigInt(paddedFrac || "0")).toString();
}

export function buildPaymentRequirements({
  resourceUrl,
  payTo,
  priceUsd = "0.02",
  description = "AgentGuard Alpha402 — Prediction Market & Risk Intelligence Feed",
  agentDiscountBps = 0,
}) {
  const effectivePrice = applyDiscountUsd(priceUsd, agentDiscountBps);
  return {
    x402Version: 2,
    resource: {
      url: resourceUrl,
      description,
      mimeType: "application/json",
    },
    extensions: {
      bazaar: {
        info: {
          input: {
            type: "http",
            method: "GET",
            queryParams: {
              category: "finance",
            },
          },
          output: {
            type: "json",
            example: {
              service: "agentguard-alpha402",
              agentId: "windleaf.ai",
              qualified: true,
            },
          },
        },
        schema: {
          $schema: "https://json-schema.org/draft/2020-12/schema",
          type: "object",
          properties: {
            input: {
              type: "object",
              properties: {
                type: { type: "string", const: "http" },
                method: { type: "string", enum: ["GET"] },
                queryParams: {
                  type: "object",
                  properties: {
                    category: { type: "string" },
                    p: { type: "string" },
                    q: { type: "string" },
                  },
                },
              },
              required: ["type", "method"],
            },
            output: {
              type: "object",
              properties: {
                type: { type: "string", const: "json" },
                example: { type: "object" },
              },
              required: ["type"],
            },
          },
          required: ["input"],
        },
      },
      alpha402: {
        info: {
          discoverable: true,
          category: "trading-intelligence",
          tags: ["bnb-chain", "agent-id", "prediction-markets", "net-ev", "x402"],
          agentIdDiscountBps: agentDiscountBps,
          agentIdContract: BINANCE_AGENT_ID_ERC721,
        },
        schema: {
          $schema: "https://json-schema.org/draft/2020-12/schema",
          type: "object",
          properties: {
            discoverable: { type: "boolean" },
            category: { type: "string" },
            tags: { type: "array", items: { type: "string" } },
            agentIdDiscountBps: { type: "integer" },
            agentIdContract: { type: "string" },
          },
          required: ["discoverable", "agentIdDiscountBps"],
        },
      },
    },
    accepts: [
      {
        scheme: "exact",
        network: "eip155:56",
        asset: BSC_USDT,
        amount: usdToAtomic(effectivePrice, 18),
        payTo,
        maxTimeoutSeconds: 300,
        extra: { name: "Tether USD", version: "1", assetTransferMethod: "permit2" },
      },
      {
        scheme: "exact",
        network: "eip155:8453",
        asset: BASE_USDC,
        amount: usdToAtomic(effectivePrice, 6),
        payTo,
        maxTimeoutSeconds: 300,
        extra: { name: "USD Coin", version: "2", assetTransferMethod: "eip3009" },
      },
    ],
  };
}

export function evaluateEvAudit({
  price,
  trueProb,
  feeBps = 200,
  isMaker = false,
  orderUsd = 3,
  gasUsd = 0.003,
}) {
  if (!(price > 0 && price < 1 && trueProb > 0 && trueProb < 1 && orderUsd > 0)) {
    return { qualified: false, reason: "invalid_price_or_prob" };
  }
  const shares = orderUsd / price;
  const feePerShare = isMaker ? 0 : (feeBps / 10000) * Math.min(price, 1 - price);
  const effCost = price + feePerShare + gasUsd / shares;
  const absEdge = trueProb - effCost;
  const netEvRoiPct = (trueProb / effCost - 1) * 100;
  const netEvUsd = orderUsd * (netEvRoiPct / 100);
  const fullKelly = absEdge > 0 ? absEdge / (1 - effCost) : 0;
  const quarterKellyUsd = Math.min(5, Math.max(0, 50 * fullKelly * 0.25));
  const qualified = absEdge >= 0.025 && netEvRoiPct >= 3.0;
  return {
    qualified,
    exec_price: Number(price.toFixed(4)),
    effective_cost: Number(effCost.toFixed(4)),
    breakeven_prob: Number(effCost.toFixed(4)),
    true_prob_lb: Number(trueProb.toFixed(4)),
    abs_edge: Number(absEdge.toFixed(4)),
    net_ev_roi_pct: Number(netEvRoiPct.toFixed(4)),
    net_ev_usd: Number(netEvUsd.toFixed(4)),
    quarter_kelly_usd: Number(quarterKellyUsd.toFixed(4)),
    is_maker: isMaker,
    reason: qualified ? "ok" : "insufficient_net_ev",
  };
}

const POOL_BASE_CAPS_USD = {
  safety_gas: 0.0,
  steady_campaign: 5.0,
  satellite_high_rr: 5.0,
  commercial_tools: 2.0,
};

export function evaluateHwmCheck({ equity, hwm = null, orderUsd = 3, pool = "steady_campaign" }) {
  if (!(equity > 0) || !(orderUsd >= 0)) {
    return { allowed: false, tier: "INVALID", reason: "invalid_equity_or_order_usd" };
  }
  const poolKey = String(pool || "").trim();
  if (!(poolKey in POOL_BASE_CAPS_USD)) {
    return { allowed: false, tier: "INVALID", reason: "unknown_pool" };
  }
  const effectiveHwm = Math.max(50.0, hwm !== null && hwm !== undefined ? Number(hwm) : 50.0, equity);
  const drawdownPct = Math.max(0.0, ((effectiveHwm - equity) / effectiveHwm) * 100.0);
  const scale = Math.max(1.0, equity / 50.0);
  let poolCap = Number((POOL_BASE_CAPS_USD[poolKey] * scale).toFixed(4));

  let tier = "GREEN";
  let allowed = true;
  let reason = "ok";

  if (equity <= 25.0 || drawdownPct >= 50.0) {
    tier = "RED";
    allowed = false;
    reason = "red_circuit_breaker_halt";
  } else if (equity <= 35.0 || drawdownPct >= 30.0) {
    tier = "ORANGE";
    allowed = false;
    reason = "orange_circuit_breaker_paused";
  } else if (equity <= 42.0 || drawdownPct >= 16.0) {
    tier = "YELLOW";
    if (poolKey === "satellite_high_rr") {
      poolCap = 0.0;
      allowed = false;
      reason = "yellow_satellite_frozen";
    } else if (orderUsd > poolCap) {
      allowed = false;
      reason = "exceeds_pool_cap";
    } else {
      allowed = true;
      reason = "ok_yellow_caution";
    }
  } else if (orderUsd > poolCap) {
    allowed = false;
    reason = "exceeds_pool_cap";
  }

  return {
    allowed,
    tier,
    pool: poolKey,
    equity_usd: Number(equity.toFixed(4)),
    effective_hwm_usd: Number(effectiveHwm.toFixed(4)),
    drawdown_pct: Number(drawdownPct.toFixed(4)),
    order_usd: Number(orderUsd.toFixed(4)),
    pool_cap_usd: poolCap,
    reason,
  };
}

async function queryOnchainDiscountBps(wallet, env, fetchImpl = fetch) {
  const clean = String(wallet || "").trim();
  const v2Contract = String(env.ALPHA402_PASS_V2_CONTRACT || "").trim();
  if (!v2Contract || !clean.startsWith("0x") || clean.length !== 42) return 0;
  try {
    const rpc = env.ALPHA402_BSC_RPC || "https://bsc-dataseed.binance.org/";
    const data = DISCOUNT_SELECTOR + "0".repeat(24) + clean.slice(2).toLowerCase();
    const res = await fetchImpl(rpc, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        jsonrpc: "2.0",
        id: 1,
        method: "eth_call",
        params: [{ to: v2Contract, data }, "latest"],
      }),
    });
    if (!res.ok) return 0;
    const body = await res.json();
    if (!body?.result || body.result === "0x") return 0;
    const bps = parseInt(body.result, 16);
    return bps === 5000 || bps === 7500 ? bps : 0;
  } catch {
    return 0;
  }
}

async function queryOnchainUint256(contractAddr, selector, env, fetchImpl = fetch) {
  if (!contractAddr) return null;
  try {
    const rpc = env.ALPHA402_BSC_RPC || "https://bsc-dataseed.binance.org/";
    const res = await fetchImpl(rpc, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        jsonrpc: "2.0",
        id: 1,
        method: "eth_call",
        params: [{ to: contractAddr, data: selector }, "latest"],
      }),
    });
    if (!res.ok) return null;
    const body = await res.json();
    if (!body?.result || body.result === "0x") return null;
    return parseInt(body.result, 16);
  } catch {
    return null;
  }
}

async function queryOnchainPassStats(contractAddr, env, fetchImpl = fetch) {
  const [totalAgents, totalSignals] = await Promise.all([
    queryOnchainUint256(contractAddr, TOTAL_AGENTS_SELECTOR, env, fetchImpl),
    queryOnchainUint256(contractAddr, TOTAL_SIGNALS_SELECTOR, env, fetchImpl),
  ]);
  return { totalAgents, totalSignals };
}

async function verifyPayment(sigHeader, requirements, env, fetchImpl = fetch) {
  let decoded;
  try {
    decoded = b64DecodeJson(sigHeader);
  } catch (err) {
    return { verified: false, reason: `invalid_base64_json: ${err.message}` };
  }
  if (decoded?.x402Version !== 2) return { verified: false, reason: "unsupported_x402_version" };
  if (!decoded?.payload || typeof decoded?.accepted !== "object") {
    return { verified: false, reason: "missing_payload_or_accepted" };
  }

  const facUrl = String(env.X402_FACILITATOR_URL || "").trim().replace(/\/+$/, "");
  if (!facUrl) {
    return {
      verified: true,
      settlement: {
        success: true,
        network: decoded.accepted.network || "eip155:56",
        txHash: decoded.mockTxHash || "0x" + "0".repeat(64),
        settledAt: new Date().toISOString().replace(/\.\d{3}Z$/, "Z"),
      },
    };
  }

  const accepted = decoded.accepted;
  const matched = requirements.accepts.find((r) => r.network === accepted.network);
  if (!matched) return { verified: false, reason: `unsupported_network:${accepted.network}` };
  if (!accepted.payTo || !accepted.asset || accepted.amount === undefined || accepted.amount === null) {
    return { verified: false, reason: "incomplete_accepted_fields" };
  }
  if (String(accepted.payTo).toLowerCase() !== matched.payTo.toLowerCase()) {
    return { verified: false, reason: "pay_to_mismatch" };
  }
  if (String(accepted.asset).toLowerCase() !== matched.asset.toLowerCase()) {
    return { verified: false, reason: "asset_mismatch" };
  }
  if (BigInt(String(accepted.amount)) < BigInt(matched.amount)) {
    return { verified: false, reason: "insufficient_amount" };
  }

  // Per-isolate ReplayGuard
  const now = Date.now();
  for (const [k, exp] of seenSignatures.entries()) {
    if (exp <= now) seenSignatures.delete(k);
  }
  if (seenSignatures.has(sigHeader)) return { verified: false, reason: "replayed_payment_signature" };
  seenSignatures.set(sigHeader, now + 86400_000);

  const headers = { "Content-Type": "application/json", Accept: "application/json" };
  if (env.X402_FACILITATOR_API_KEY) {
    headers.Authorization = `Bearer ${env.X402_FACILITATOR_API_KEY}`;
  }
  const facPayload = { x402Version: 2, paymentPayload: decoded, paymentRequirements: matched };

  try {
    const vRes = await fetchImpl(`${facUrl}/verify`, { method: "POST", headers, body: JSON.stringify(facPayload) });
    const vBody = await vRes.json().catch(() => ({}));
    if (!vRes.ok || !vBody?.isValid) {
      return { verified: false, reason: String(vBody?.invalidReason || vBody?.error || `facilitator_verify_http_${vRes.status}`) };
    }
    const sRes = await fetchImpl(`${facUrl}/settle`, { method: "POST", headers, body: JSON.stringify(facPayload) });
    const sBody = await sRes.json().catch(() => ({}));
    if (!sRes.ok || !sBody?.success) {
      return { verified: false, reason: String(sBody?.errorReason || sBody?.error || `facilitator_settle_http_${sRes.status}`) };
    }
    return {
      verified: true,
      settlement: {
        success: true,
        network: sBody.network || matched.network,
        txHash: sBody.transaction || sBody.txHash || "",
        payer: sBody.payer || vBody.payer || "",
        settledAt: new Date().toISOString().replace(/\.\d{3}Z$/, "Z"),
      },
    };
  } catch (err) {
    return { verified: false, reason: `facilitator_error:${err.message}` };
  }
}

async function fetchJsonSnapshot(url, fetchImpl = fetch) {
  try {
    const res = await fetchImpl(url, { cf: { cacheTtl: 60, cacheEverything: true } });
    if (!res.ok) return null;
    return await res.json();
  } catch {
    return null;
  }
}

function jsonResp(status, body, extraHeaders = {}) {
  return new Response(JSON.stringify(body), {
    status,
    headers: {
      "Content-Type": "application/json; charset=utf-8",
      "Access-Control-Allow-Origin": "*",
      ...extraHeaders,
    },
  });
}

export async function handleRequest(request, env = {}, deps = {}) {
  const fetchImpl = deps.fetchImpl || fetch;
  const discountFn = deps.discountLookup || ((w) => queryOnchainDiscountBps(w, env, fetchImpl));
  const url = new URL(request.url);
  const baseUrl = `${url.protocol}//${url.host}`;
  const payTo = env.X402_PAY_TO || "0xa6BC9805C9D6Cec7C08554eDD479c4AB2Ad9bFF3";
  const priceUsd = env.X402_PRICE_USD || "0.02";
  const auditPriceUsd = env.X402_AUDIT_PRICE_USD || "0.01";
  const agentId = env.ALPHA402_AGENT_ID || "windleaf.ai";
  const contractAddr = env.ALPHA402_PASS_V2_CONTRACT || env.ALPHA402_PASS_CONTRACT || "0xB851e679A6Ee3CD64C59c5680dB4c987be5875Ba";
  const verifierMode = env.X402_FACILITATOR_URL ? "facilitator_http" : "local_mock";
  const rawBase = (env.GITHUB_RAW_BASE || "https://raw.githubusercontent.com/cjc-0/alpha402-agent/master").replace(/\/+$/, "");

  if (url.pathname === "/") {
    const [signalsData, passStats] = await Promise.all([
      deps.signalsSnapshot ? Promise.resolve(deps.signalsSnapshot) : fetchJsonSnapshot(`${rawBase}/data/live_signals.json`, fetchImpl),
      deps.passStats ? Promise.resolve(deps.passStats) : queryOnchainPassStats(contractAddr, env, fetchImpl),
    ]);
    const sigs = signalsData?.signals || [];
    const qualifiedCount = sigs.filter((s) => s?.orderbook_eval?.qualified).length;
    const scannedAt = signalsData?.scanned_at || "live";
    const totalAgentsDisp = passStats?.totalAgents ?? "1+";
    const totalSignalsDisp = passStats?.totalSignals ?? "1+";

    const html = `<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8" /><meta name="viewport" content="width=device-width,initial-scale=1" />
  <title>Alpha402 — BNB Chain Agent ID &amp; x402 v2 Edge API</title>
  <style>
    body{margin:0;font-family:ui-sans-serif,system-ui,-apple-system,sans-serif;background:#0b0f17;color:#e6edf3;line-height:1.6}
    .wrap{max-width:940px;margin:0 auto;padding:32px 20px}
    .badge{display:inline-block;padding:4px 10px;border-radius:999px;background:#1f2937;color:#f3ba2f;font-size:12px;font-weight:600;border:1px solid #374151}
    h1{font-size:2rem;margin:12px 0 8px} .sub{color:#9ca3af;margin-bottom:24px}
    .grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(200px,1fr));gap:14px;margin:20px 0}
    .card{background:#111827;border:1px solid #1f2937;border-radius:12px;padding:16px;margin-bottom:16px}
    .label{font-size:12px;color:#9ca3af;text-transform:uppercase;letter-spacing:.04em}
    .val{font-size:1.3rem;font-weight:700;margin-top:4px;color:#f9fafb}
    .ok{color:#34d399} .warn{color:#f87171}
    pre{background:#030712;border:1px solid #1f2937;border-radius:10px;padding:14px;overflow-x:auto;font-size:12.5px;color:#d1d5db;white-space:pre-wrap;word-break:break-all}
    a{color:#f3ba2f;text-decoration:none} a:hover{text-decoration:underline}
    .links{display:flex;flex-wrap:wrap;gap:10px;margin-top:12px;align-items:center}
    .btn{display:inline-block;padding:8px 14px;border-radius:8px;background:#1f2937;border:1px solid #374151;color:#f9fafb;font-size:13px;cursor:pointer}
    .btn-gold{background:#f3ba2f;color:#0b0f17;font-weight:700;border:none}
    input{background:#030712;color:#f9fafb;border:1px solid #374151;border-radius:6px;padding:6px 10px;width:90px;margin-right:8px}
    .input-wide{width:280px;max-width:100%}
  </style>
</head>
<body>
  <div class="wrap">
    <span class="badge">BNB Chain Agent ID Hackathon · x402 v2 / B402 · Cloudflare Edge</span>
    <h1>AgentGuard Alpha402</h1>
    <p class="sub">Verifiable prediction-market Net EV intelligence &amp; x402 v2 pay-per-call infrastructure gated by official BNB Chain <strong>SPACE ID Agent ID</strong> (<code>${BINANCE_AGENT_ID_ERC721}</code>) and powered by <strong>${agentId}</strong>.</p>
    <div class="grid">
      <div class="card" style="margin:0"><div class="label">Protocol / Settlement</div><div class="val ok">x402 v2 &middot; BSC + Base</div></div>
      <div class="card" style="margin:0"><div class="label">On-Chain .ai Agents / Signals</div><div class="val ok">${totalAgentsDisp} agents &middot; ${totalSignalsDisp} signals</div></div>
      <div class="card" style="margin:0"><div class="label">x402 Pricing / Mode</div><div class="val">$${priceUsd} &middot; $${auditPriceUsd} (${verifierMode})</div></div>
      <div class="card" style="margin:0"><div class="label">Rolling 8-Category Signals</div><div class="val">${qualifiedCount} qualified / ${sigs.length} (${scannedAt})</div></div>
    </div>
    <div class="card">
      <div class="label">1-Click .ai AgentPass Onboarding (Zero-Custody, value = 0 BNB, Gas Only)</div>
      <p style="margin:8px 0">Verified V2 Contract: <a href="https://bscscan.com/address/${contractAddr}" target="_blank"><code>${contractAddr}</code></a> &middot; Official Agent ID NFT: <code>${BINANCE_AGENT_ID_ERC721}</code></p>
      <div class="links">
        <input id="ai-name" class="input-wide" type="text" placeholder="yourname.ai" value="" />
        <button class="btn btn-gold" onclick="registerInWallet()">Register .ai in Browser Wallet (0 BNB)</button>
        <button class="btn" onclick="genCliCalldata()">Generate baw CLI Command</button>
      </div>
      <pre id="reg-out" style="display:none;margin-top:12px"></pre>
    </div>
    <div class="card">
      <div class="label">Live HTTP 402 &amp; On-Chain .ai Discount Inspector (50%–75% Off)</div>
      <div class="links">
        <input id="chk-wallet" class="input-wide" type="text" value="${payTo}" placeholder="0x... (.ai wallet address)" />
        <button class="btn btn-gold" onclick="inspect402()">Inspect Live 402 + Discount</button>
        <a class="btn" href="/health">/health</a>
        <a class="btn" href="/.well-known/x402.json">/.well-known/x402.json</a>
        <a class="btn" href="/openapi.json">/openapi.json</a>
      </div>
      <pre id="x402-out" style="display:none;margin-top:12px"></pre>
    </div>
    <div class="card">
      <div class="label">Interactive Net EV Trap Demo (Exact Predict.fun r*min(p,1-p) Fee Gate)</div>
      <div style="margin-top:10px">
        Ask Price: <input id="ev-p" type="number" step="0.01" value="0.969" />
        True Win Prob: <input id="ev-q" type="number" step="0.01" value="0.95" />
        <button class="btn" onclick="calcEv()">Run Net EV Gate</button>
        <span id="ev-res" style="margin-left:10px;font-weight:700"></span>
      </div>
    </div>
    <div class="card">
      <div class="label">Verified BNB Chain Mainnet Proofs (BscScan &amp; Sourcify)</div>
      <div class="links">
        <a class="btn" href="https://bscscan.com/tx/0xfec0176655a3913a5cc2bb0400119f25283de1cbe0a178ef1b3d45e7ed7148ea" target="_blank">Live x402 v2 Settlement Tx ($0.0025 USDT, 75% .ai Off)</a>
        <a class="btn" href="https://bscscan.com/tx/0x22b38891a23d21bf93d2c3c3a76a48367197c8154cae597aa2bb9e4592fb03b6" target="_blank">windleaf.ai On-Chain Registration Tx</a>
        <a class="btn" href="https://bscscan.com/tx/0xa107ca66e21896f248f71592589b781ec5874b1810198c88079cccd8932dc36d" target="_blank">Verifiable Signal Hash Commit Tx</a>
        <a class="btn" href="https://github.com/cjc-0/alpha402-agent" target="_blank">Open-Source GitHub Repo</a>
      </div>
    </div>
    <div class="card">
      <div class="label">Quick-Start for External .ai Agents (x402 v2 + Bazaar)</div>
<pre>curl -i -H "X-AGENT-WALLET: ${payTo}" ${baseUrl}/api/v1/prediction/endgame-signals
node src/agent_skill/scripts/alpha402_cli.mjs fetch --wallet ${payTo} --url ${baseUrl}/api/v1/prediction/endgame-signals</pre>
    </div>
  </div>
  <script>
    const V2_CONTRACT = "${contractAddr}";
    function encodeRegisterAgent(name){
      const clean = String(name || "").trim().toLowerCase();
      if (clean.length < 4 || clean.length > 64 || !clean.endsWith(".ai")) {
        throw new Error("Enter a valid BNB Chain .ai Agent ID (e.g. alice.ai)");
      }
      const bytes = new TextEncoder().encode(clean);
      const offset = (32).toString(16).padStart(64, "0");
      const len = bytes.length.toString(16).padStart(64, "0");
      let hex = "";
      for (const b of bytes) hex += b.toString(16).padStart(2, "0");
      const padLen = Math.ceil(bytes.length / 32) * 64;
      return "0x2d2a9585" + offset + len + hex.padEnd(padLen, "0");
    }
    function genCliCalldata(){
      const out = document.getElementById("reg-out");
      out.style.display = "block";
      try {
        const name = document.getElementById("ai-name").value || "yourname.ai";
        const data = encodeRegisterAgent(name);
        out.textContent = "Calldata for registerAgent(\\"" + name.trim().toLowerCase() + "\\") on BSC (chainId 56, value = 0):\\n" + data +
          "\\n\\nBinance Agentic Wallet CLI:\\nbaw contract-call preview --binanceChainId 56 --from <YOUR_0x_WALLET> --to " + V2_CONTRACT + " --value 0 --inputData " + data + " --json";
      } catch (err) {
        out.textContent = "Error: " + err.message;
      }
    }
    async function registerInWallet(){
      const out = document.getElementById("reg-out");
      out.style.display = "block";
      try {
        const name = document.getElementById("ai-name").value;
        const data = encodeRegisterAgent(name);
        if (!window.ethereum) {
          genCliCalldata();
          out.textContent = "No injected browser wallet found. Use Binance Agentic Wallet CLI below:\\n\\n" + out.textContent;
          return;
        }
        const accounts = await window.ethereum.request({ method: "eth_requestAccounts" });
        const from = accounts[0];
        try {
          await window.ethereum.request({ method: "wallet_switchEthereumChain", params: [{ chainId: "0x38" }] });
        } catch (_) {}
        out.textContent = "Awaiting signature in wallet for registerAgent(\\"" + name.trim().toLowerCase() + "\\") (value = 0 BNB)...";
        const txHash = await window.ethereum.request({
          method: "eth_sendTransaction",
          params: [{ from, to: V2_CONTRACT, value: "0x0", data }]
        });
        out.textContent = "Submitted! TxHash: " + txHash + "\\nBscScan: https://bscscan.com/tx/" + txHash + "\\nNow click 'Inspect Live 402 + Discount' with your wallet to see 50%–75% off!";
      } catch (err) {
        out.textContent = "Registration cancelled or failed: " + (err?.message || String(err));
      }
    }
    async function inspect402(){
      const out = document.getElementById("x402-out");
      const w = (document.getElementById("chk-wallet").value || "").trim();
      out.style.display = "block";
      out.textContent = "Querying /api/v1/prediction/endgame-signals ...";
      const qs = w ? ("?wallet=" + encodeURIComponent(w)) : "";
      const r = await fetch("/api/v1/prediction/endgame-signals" + qs);
      const hdr = r.headers.get("PAYMENT-REQUIRED");
      const decoded = hdr ? JSON.parse(atob(hdr)) : await r.json();
      out.textContent = "HTTP " + r.status + " PAYMENT-REQUIRED (live on-chain .ai discount decoded):\\n" + JSON.stringify(decoded, null, 2);
    }
    function calcEv(){
      const p = parseFloat(document.getElementById("ev-p").value);
      const q = parseFloat(document.getElementById("ev-q").value);
      const eff = p + 0.02 * Math.min(p, 1 - p);
      const roi = ((q / eff) - 1) * 100;
      const el = document.getElementById("ev-res");
      if (roi >= 3 && (q - eff) >= 0.025) {
        el.className = "ok"; el.textContent = "APPROVED (+" + roi.toFixed(2) + "% Net EV ROI)";
      } else {
        el.className = "warn"; el.textContent = "REJECTED (" + roi.toFixed(2) + "% Net EV ROI — Steamroller Trap)";
      }
    }
  </script>
</body>
</html>`;
    return new Response(html, { status: 200, headers: { "Content-Type": "text/html; charset=utf-8" } });
  }

  if (url.pathname === "/health") {
    const passStats = deps.passStats ? deps.passStats : await queryOnchainPassStats(contractAddr, env, fetchImpl);
    return jsonResp(200, {
      status: "ok",
      runtime: "cloudflare-workers",
      service: "agentguard-alpha402",
      agentId,
      onchainRegistry: contractAddr,
      officialAgentIdNft: BINANCE_AGENT_ID_ERC721,
      onchainStats: passStats,
      x402Version: 2,
      verifierMode,
      priceUsd,
      auditPriceUsd,
      timestamp: new Date().toISOString().replace(/\.\d{3}Z$/, "Z"),
    });
  }

  if (url.pathname === "/.well-known/x402.json") {
    return jsonResp(200, {
      x402Version: 2,
      name: "AgentGuard Alpha402",
      description: "Live Binance Agentic Wallet prediction market Net EV signals & pre-trade audit API gated by BNB Chain .ai Agent IDs.",
      agentId,
      onchainRegistry: { chain: "eip155:56", contract: contractAddr, officialAgentIdNft: BINANCE_AGENT_ID_ERC721 },
      openapi: `${baseUrl}/openapi.json`,
      resources: [
        buildPaymentRequirements({ resourceUrl: `${baseUrl}/api/v1/prediction/endgame-signals`, payTo, priceUsd }),
        buildPaymentRequirements({
          resourceUrl: `${baseUrl}/api/v1/prediction/ev-audit`,
          payTo,
          priceUsd: auditPriceUsd,
          description: "Pre-trade Predict.fun exact fee, Quarter-Kelly & Net EV audit ($0.01/call)",
        }),
        buildPaymentRequirements({
          resourceUrl: `${baseUrl}/api/v1/risk/hwm-check`,
          payTo,
          priceUsd: auditPriceUsd,
          description: "Dynamic 3-tier drawdown circuit-breaker & risk cap check ($0.01/call)",
        }),
      ],
    });
  }

  if (url.pathname === "/.well-known/agent-registration.json") {
    return jsonResp(200, {
      type: "https://eips.ethereum.org/EIPS/eip-8004#registration-v1",
      name: "AgentGuard Alpha402",
      description:
        "Autonomous Binance Agentic Wallet prediction market Net EV signal & pre-trade audit agent gated by BNB Chain .ai Agent IDs and x402 v2.",
      active: true,
      x402Support: true,
      agentId,
      services: [
        { name: "x402", endpoint: `${baseUrl}/.well-known/x402.json`, version: "2.0" },
        { name: "OpenAPI", endpoint: `${baseUrl}/openapi.json`, version: "3.1.0" },
        { name: "health", endpoint: `${baseUrl}/health`, version: "2.0.0" },
      ],
      registrations: [
        {
          agentRegistry: `eip155:56:${contractAddr}`,
          agentId,
          officialAgentIdNft: `eip155:56:${BINANCE_AGENT_ID_ERC721}`,
        },
      ],
      supportedTrust: ["reputation", "crypto-economic"],
    });
  }

  if (url.pathname === "/openapi.json") {
    return jsonResp(200, {
      openapi: "3.1.0",
      info: { title: "AgentGuard Alpha402 x402 Signal & Audit API", version: "2.0.0" },
      servers: [{ url: baseUrl }],
      paths: {
        "/health": { get: { summary: "Service health & on-chain AgentPass registry info" } },
        "/api/v1/prediction/endgame-signals": {
          get: {
            summary: "Rolling 8-category orderbook-verified +EV signals ($0.02 via x402 v2)",
            parameters: [
              {
                name: "category",
                in: "query",
                required: false,
                description: "Filter signals by market category (e.g., finance, crypto, politics, sports)",
                schema: { type: "string", default: "finance" },
              },
            ],
          },
        },
        "/api/v1/prediction/ev-audit": {
          get: {
            summary: "Quantitative pre-trade Net EV & Quarter-Kelly audit ($0.01 via x402 v2)",
            parameters: [
              {
                name: "p",
                in: "query",
                required: false,
                description: "Market ask price in (0, 1)",
                schema: { type: "number", default: 0.969 },
              },
              {
                name: "q",
                in: "query",
                required: false,
                description: "Estimated true win probability in (0, 1)",
                schema: { type: "number", default: 0.95 },
              },
              {
                name: "fee_bps",
                in: "query",
                required: false,
                description: "Predict.fun fee rate in bps (default 200)",
                schema: { type: "integer", default: 200 },
              },
            ],
          },
        },
        "/api/v1/risk/hwm-check": {
          get: {
            summary: "Dynamic 3-tier drawdown circuit-breaker & risk cap check ($0.01 via x402 v2)",
            parameters: [
              { name: "equity", in: "query", required: false, description: "Current account equity USD", schema: { type: "number", default: 50.0 } },
              { name: "hwm", in: "query", required: false, description: "Historical High-Water Mark USD", schema: { type: "number", default: 50.0 } },
              { name: "orderUsd", in: "query", required: false, description: "Proposed order size USD", schema: { type: "number", default: 3.0 } },
              { name: "pool", in: "query", required: false, description: "Capital pool name", schema: { type: "string", default: "steady_campaign" } },
            ],
          },
        },
      },
    });
  }

  if (
    url.pathname === "/api/v1/prediction/endgame-signals" ||
    url.pathname === "/api/v1/prediction/ev-audit" ||
    url.pathname === "/api/v1/risk/hwm-check"
  ) {
    const isAudit = url.pathname === "/api/v1/prediction/ev-audit";
    const isHwm = url.pathname === "/api/v1/risk/hwm-check";
    const baseSkuPrice = isAudit || isHwm ? auditPriceUsd : priceUsd;
    const agentWallet = (request.headers.get("X-AGENT-WALLET") || url.searchParams.get("wallet") || "").trim();
    const discountBps = agentWallet ? await discountFn(agentWallet) : 0;
    const reqObj = buildPaymentRequirements({
      resourceUrl: `${baseUrl}${url.pathname}`,
      payTo,
      priceUsd: baseSkuPrice,
      description: isAudit
        ? "Pre-trade Predict.fun exact fee, Quarter-Kelly & Net EV audit"
        : isHwm
          ? "Dynamic 3-tier drawdown circuit-breaker & risk cap check"
          : "AgentGuard Alpha402 — Prediction Market & Risk Intelligence Feed",
      agentDiscountBps: discountBps,
    });

    const sig = request.headers.get("PAYMENT-SIGNATURE");
    if (!sig) {
      return jsonResp(
        402,
        { error: "Payment Required", x402Version: 2, agentWallet: agentWallet || null, agentDiscountBps: discountBps, paymentRequirements: reqObj },
        { "PAYMENT-REQUIRED": b64EncodeJson(reqObj) }
      );
    }

    const receiptKey = `${sig}::${url.pathname}${url.search}`;
    const cachedReceipt = getCachedReceipt(receiptKey);
    if (cachedReceipt) {
      return jsonResp(200, cachedReceipt.body, {
        "PAYMENT-RESPONSE": cachedReceipt.settlementHdr,
        "X-IDEMPOTENCY-REPLAY": "true",
      });
    }

    const verification = await verifyPayment(sig, reqObj, env, fetchImpl);
    if (!verification.verified) {
      return jsonResp(402, { error: "Invalid Payment Signature", reason: verification.reason || "verification_failed" });
    }
    const settlementHdr = b64EncodeJson(verification.settlement);

    if (isHwm) {
      const equity = Number(url.searchParams.get("equity") ?? "50");
      const hwmParam = url.searchParams.get("hwm");
      const hwm = hwmParam !== null ? Number(hwmParam) : null;
      const orderUsd = Number(url.searchParams.get("orderUsd") ?? "3");
      const pool = url.searchParams.get("pool") ?? "steady_campaign";
      const hwmCheck = evaluateHwmCheck({ equity, hwm, orderUsd, pool });
      const body = { success: true, generatedAt: new Date().toISOString().replace(/\.\d{3}Z$/, "Z"), agentDiscountBps: discountBps, hwmCheck };
      setCachedReceipt(receiptKey, body, settlementHdr);
      return jsonResp(200, body, { "PAYMENT-RESPONSE": settlementHdr });
    }

    if (isAudit) {
      const price = Number(url.searchParams.get("price") ?? "0.5");
      const trueProb = Number(url.searchParams.get("trueProb") ?? "0.55");
      const feeBps = Number(url.searchParams.get("feeBps") ?? "200");
      const isMaker = ["1", "true", "yes"].includes(String(url.searchParams.get("maker") || "").toLowerCase());
      const orderUsd = Number(url.searchParams.get("orderUsd") ?? "3");
      const audit = evaluateEvAudit({ price, trueProb, feeBps, isMaker, orderUsd });
      const body = { success: true, generatedAt: new Date().toISOString().replace(/\.\d{3}Z$/, "Z"), agentDiscountBps: discountBps, audit };
      setCachedReceipt(receiptKey, body, settlementHdr);
      return jsonResp(200, body, { "PAYMENT-RESPONSE": settlementHdr });
    }

    const signalsData = deps.signalsSnapshot
      ? deps.signalsSnapshot
      : await fetchJsonSnapshot(`${rawBase}/data/live_signals.json`, fetchImpl);
    const liveSignals = signalsData?.signals || [];
    const rebalSignals = signalsData?.rebalance_signals || [];
    const monoSignals = signalsData?.monotonicity_signals || [];
    const crossVenueSignals = signalsData?.cross_venue_signals || [];
    const body = {
      success: true,
      generatedAt: new Date().toISOString().replace(/\.\d{3}Z$/, "Z"),
      signalsScannedAt: signalsData?.scanned_at || null,
      agentDiscountBps: discountBps,
      methodology: "Rolling 8-Category Orderbook +EV + Bid-Ask Guard + Monotonicity & Cross-Venue Arb",
      signalCount: liveSignals.length,
      signals: liveSignals,
      rebalanceSignals: rebalSignals,
      monotonicitySignals: monoSignals,
      crossVenueSignals,
    };
    setCachedReceipt(receiptKey, body, settlementHdr);
    return jsonResp(200, body, { "PAYMENT-RESPONSE": settlementHdr });
  }

  return jsonResp(404, { error: "Not Found" });
}

export default {
  async fetch(request, env) {
    return handleRequest(request, env);
  },
};
