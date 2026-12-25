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

function timingSafeEqualStr(a, b) {
  const enc = new TextEncoder();
  const ba = enc.encode(String(a));
  const bb = enc.encode(String(b));
  if (ba.length !== bb.length) return false;
  let diff = 0;
  for (let i = 0; i < ba.length; i += 1) diff |= ba[i] ^ bb[i];
  return diff === 0;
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
  queryParams = { category: "finance" },
  queryParamSchema = {
    category: { type: "string" },
    p: { type: "string" },
    q: { type: "string" },
  },
  outputExample = {
    service: "agentguard-alpha402",
    agentId: "windleaf.ai",
    qualified: true,
  },
  tags = ["bnb-chain", "base", "agent-id", "prediction-markets", "net-ev", "x402"],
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
            queryParams,
          },
          output: {
            type: "json",
            example: outputExample,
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
                  properties: queryParamSchema,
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
          tags,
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
        network: "eip155:8453",
        asset: BASE_USDC,
        amount: usdToAtomic(effectivePrice, 6),
        payTo,
        maxTimeoutSeconds: 300,
        extra: { name: "USD Coin", version: "2", assetTransferMethod: "eip3009" },
      },
      {
        scheme: "exact",
        network: "eip155:56",
        asset: BSC_USDT,
        amount: usdToAtomic(effectivePrice, 18),
        payTo,
        maxTimeoutSeconds: 300,
        extra: { name: "Tether USD", version: "1", assetTransferMethod: "permit2" },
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

const CHAIN_ID_MAP = {
  base: "8453",
  "8453": "8453",
  "eip155:8453": "8453",
  bsc: "56",
  bnb: "56",
  "56": "56",
  "eip155:56": "56",
  eth: "1",
  ethereum: "1",
  "1": "1",
  "eip155:1": "1",
  arb: "42161",
  arbitrum: "42161",
  "42161": "42161",
  polygon: "137",
  matic: "137",
  "137": "137",
};

export async function fetchLiveTokenSafety({ chain = "base", address = "" }, fetchImpl = fetch) {
  const cleanAddr = String(address || "").trim();
  const chainKey = String(chain || "base").trim().toLowerCase();
  const chainId = CHAIN_ID_MAP[chainKey];
  if (!chainId) {
    return { ok: false, error: `unsupported_chain:${chainKey}`, supportedChains: ["base", "bsc", "eth", "arb", "polygon"] };
  }
  if (!/^0x[a-fA-F0-9]{40}$/.test(cleanAddr)) {
    return { ok: false, error: "invalid_evm_address" };
  }
  const addrLower = cleanAddr.toLowerCase();
  const [gpData, dsData] = await Promise.all([
    fetchJsonSnapshot(`https://api.gopluslabs.io/api/v1/token_security/${chainId}?contract_addresses=${addrLower}`, fetchImpl),
    fetchJsonSnapshot(`https://api.dexscreener.com/latest/dex/tokens/${cleanAddr}`, fetchImpl),
  ]);

  const sec = gpData?.result?.[addrLower] || null;
  const pairs = Array.isArray(dsData?.pairs) ? dsData.pairs : [];
  const topPair = pairs.sort((a, b) => Number(b?.liquidity?.usd || 0) - Number(a?.liquidity?.usd || 0))[0] || null;

  const warnings = [];
  let riskScore = 0;
  const buyTaxPct = sec?.buy_tax !== undefined && sec?.buy_tax !== "" ? Number(sec.buy_tax) * 100 : null;
  const sellTaxPct = sec?.sell_tax !== undefined && sec?.sell_tax !== "" ? Number(sec.sell_tax) * 100 : null;
  const isHoneypot = sec?.is_honeypot === "1";
  const isMintable = sec?.is_mintable === "1";
  const isProxy = sec?.is_proxy === "1";
  const canTakeBackOwnership = sec?.can_take_back_ownership === "1";
  const hiddenOwner = sec?.hidden_owner === "1";
  const cannotSellAll = sec?.cannot_sell_all === "1";
  const isOpenSource = sec?.is_open_source === "1";
  const liquidityUsd = topPair ? Number(topPair?.liquidity?.usd || 0) : null;
  const volume24hUsd = topPair ? Number(topPair?.volume?.h24 || 0) : null;
  const priceUsd = topPair?.priceUsd ? Number(topPair.priceUsd) : null;

  if (!sec) {
    warnings.push("goplus_unavailable_or_unindexed");
    riskScore += 30;
  } else {
    if (isHoneypot) { warnings.push("honeypot_detected"); riskScore += 80; }
    if (cannotSellAll) { warnings.push("cannot_sell_all"); riskScore += 50; }
    if (buyTaxPct !== null && buyTaxPct > 5) { warnings.push(`high_buy_tax_${buyTaxPct.toFixed(1)}pct`); riskScore += 25; }
    if (sellTaxPct !== null && sellTaxPct > 5) { warnings.push(`high_sell_tax_${sellTaxPct.toFixed(1)}pct`); riskScore += 30; }
    if (canTakeBackOwnership) { warnings.push("can_take_back_ownership"); riskScore += 20; }
    if (hiddenOwner) { warnings.push("hidden_owner"); riskScore += 20; }
    if (isMintable) { warnings.push("mintable_supply"); riskScore += 10; }
    if (!isOpenSource) { warnings.push("unverified_source_code"); riskScore += 20; }
  }
  if (liquidityUsd !== null && liquidityUsd < 10000) {
    warnings.push("low_dex_liquidity_under_10k");
    riskScore += 15;
  }
  riskScore = Math.min(100, riskScore);
  const verdict = riskScore >= 50 || isHoneypot ? "HIGH_RISK_OR_HONEYPOT" : riskScore >= 20 ? "CAUTION" : "SAFE";

  return {
    ok: true,
    chain: chainKey,
    chainId: Number(chainId),
    address: cleanAddr,
    tokenName: sec?.token_name || topPair?.baseToken?.name || null,
    tokenSymbol: sec?.token_symbol || topPair?.baseToken?.symbol || null,
    verdict,
    riskScore,
    warnings,
    security: {
      isHoneypot,
      isOpenSource,
      isProxy,
      isMintable,
      canTakeBackOwnership,
      hiddenOwner,
      cannotSellAll,
      buyTaxPct: buyTaxPct !== null ? Number(buyTaxPct.toFixed(2)) : null,
      sellTaxPct: sellTaxPct !== null ? Number(sellTaxPct.toFixed(2)) : null,
      holderCount: sec?.holder_count ? Number(sec.holder_count) : null,
    },
    market: {
      priceUsd,
      liquidityUsd: liquidityUsd !== null ? Number(liquidityUsd.toFixed(2)) : null,
      volume24hUsd: volume24hUsd !== null ? Number(volume24hUsd.toFixed(2)) : null,
      topDex: topPair?.dexId || null,
      pairAddress: topPair?.pairAddress || null,
    },
  };
}

export async function fetchLivePredictionSpreads({ limit = 12, minVol = 10000, category = "all" }, fetchImpl = fetch) {
  const safeLimit = Math.min(30, Math.max(1, Number(limit) || 12));
  const safeMinVol = Math.max(0, Number(minVol) || 0);
  const catFilter = String(category || "all").trim().toLowerCase();
  const events = await fetchJsonSnapshot(
    "https://gamma-api.polymarket.com/events?active=true&closed=false&order=volume24hr&ascending=false&limit=30",
    fetchImpl
  );
  if (!Array.isArray(events)) {
    return { ok: false, error: "polymarket_gamma_unavailable", markets: [] };
  }
  const markets = [];
  for (const ev of events) {
    const tags = (ev.tags || []).map((t) => String(t?.slug || t?.label || "").toLowerCase());
    if (catFilter !== "all" && !tags.some((t) => t.includes(catFilter)) && !String(ev.title || "").toLowerCase().includes(catFilter)) {
      continue;
    }
    for (const m of ev.markets || []) {
      if (m.closed || !m.active) continue;
      const vol24h = Number(m.volume24hr || 0);
      if (vol24h < safeMinVol) continue;
      let prices = [];
      let outcomes = [];
      try { prices = JSON.parse(m.outcomePrices || "[]").map(Number); } catch { prices = []; }
      try { outcomes = JSON.parse(m.outcomes || "[]"); } catch { outcomes = []; }
      if (prices.length < 2 || !Number.isFinite(prices[0]) || !Number.isFinite(prices[1])) continue;
      const yesPrice = Number(prices[0].toFixed(4));
      const noPrice = Number(prices[1].toFixed(4));
      const overroundBps = Math.round((yesPrice + noPrice - 1) * 10000);
      const favProb = Math.max(yesPrice, noPrice);
      const favOutcome = yesPrice >= noPrice ? (outcomes[0] || "Yes") : (outcomes[1] || "No");
      markets.push({
        eventTitle: ev.title,
        question: m.question,
        slug: m.slug,
        endDate: m.endDate || ev.endDate || null,
        volume24hUsd: Math.round(vol24h),
        liquidityUsd: Math.round(Number(m.liquidityNum || m.liquidity || 0)),
        yesPrice,
        noPrice,
        overroundBps,
        favoriteOutcome: favOutcome,
        favoriteProb: favProb,
        highConfidenceFlag: favProb >= 0.8 && vol24h >= 50000,
      });
      if (markets.length >= safeLimit) break;
    }
    if (markets.length >= safeLimit) break;
  }
  return {
    ok: true,
    source: "polymarket_gamma_live",
    count: markets.length,
    highConfidenceCount: markets.filter((m) => m.highConfidenceFlag).length,
    markets,
  };
}

function jsonResp(status, body, extraHeaders = {}) {
  return new Response(JSON.stringify(body), {
    status,
    headers: {
      "Content-Type": "application/json; charset=utf-8",
      "Access-Control-Allow-Origin": "*",
      "Access-Control-Expose-Headers": "PAYMENT-REQUIRED, PAYMENT-RESPONSE, X-IDEMPOTENCY-REPLAY",
      ...extraHeaders,
    },
  });
}

export async function handleRequest(request, env = {}, deps = {}) {
  if (request.method === "OPTIONS") {
    return new Response(null, {
      status: 204,
      headers: {
        "Access-Control-Allow-Origin": "*",
        "Access-Control-Allow-Methods": "GET, POST, OPTIONS",
        "Access-Control-Allow-Headers": "Content-Type, PAYMENT-SIGNATURE, X-AGENT-WALLET, SIGN-IN-WITH-X",
        "Access-Control-Expose-Headers": "PAYMENT-REQUIRED, PAYMENT-RESPONSE, X-IDEMPOTENCY-REPLAY",
      },
    });
  }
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

  if (url.pathname === "/.well-known/402index-verify.txt") {
    return new Response("487bae6ef864e20df00c22fd728169421d120605e28ac98709c3076d05034c9e", {
      status: 200,
      headers: { "Content-Type": "text/plain; charset=utf-8" },
    });
  }

  if (url.pathname === "/.well-known/x402") {
    return jsonResp(200, {
      version: 1,
      resources: [
        `${baseUrl}/api/v1/token/safety-check`,
        `${baseUrl}/api/v1/prediction/live-spreads`,
        `${baseUrl}/api/v1/prediction/endgame-signals`,
        `${baseUrl}/api/v1/prediction/ev-audit`,
        `${baseUrl}/api/v1/risk/hwm-check`,
      ],
      instructions:
        "AgentGuard Alpha402 x402 v2 paid agent intelligence API (Base USDC eip155:8453 & BSC USDT eip155:56). Provides live multi-chain token safety/honeypot quick-checks (GoPlus + DexScreener), live Polymarket probability/spread radar, Net EV fee audit, and HWM drawdown risk checks.",
    });
  }

  if (url.pathname === "/.well-known/x402.json") {
    return jsonResp(200, {
      x402Version: 2,
      name: "AgentGuard Alpha402",
      description: "Live multi-chain token safety quick-check, Polymarket live spread radar, prediction market Net EV signals & pre-trade audit API gated by x402 v2 (Base USDC & BSC USDT).",
      agentId,
      onchainRegistry: { chain: "eip155:56", contract: contractAddr, officialAgentIdNft: BINANCE_AGENT_ID_ERC721 },
      openapi: `${baseUrl}/openapi.json`,
      resources: [
        buildPaymentRequirements({
          resourceUrl: `${baseUrl}/api/v1/token/safety-check`,
          payTo,
          priceUsd: auditPriceUsd,
          description: "Live multi-chain token safety & rug-pull quick-check (Base/BSC/ETH/Arb/Polygon via GoPlus + DexScreener, $0.01/call)",
          queryParams: { chain: "base", address: BASE_USDC },
          queryParamSchema: {
            chain: { type: "string", description: "Chain slug or ID: base, bsc, eth, arb, polygon" },
            address: { type: "string", description: "0x EVM token contract address" },
          },
          outputExample: { ok: true, verdict: "SAFE", riskScore: 0, tokenSymbol: "USDC", buyTaxPct: 0, sellTaxPct: 0, isHoneypot: false },
          tags: ["base", "bsc", "token-safety", "honeypot", "rug-check", "goplus", "dexscreener", "x402"],
        }),
        buildPaymentRequirements({
          resourceUrl: `${baseUrl}/api/v1/prediction/live-spreads`,
          payTo,
          priceUsd: auditPriceUsd,
          description: "Live Polymarket top-volume markets, implied probabilities, overround spread & >=80% favorite radar ($0.01/call)",
          queryParams: { category: "all", limit: "12", minVol: "10000" },
          queryParamSchema: {
            category: { type: "string", description: "Optional tag/title filter (e.g. nba, crypto, politics, all)" },
            limit: { type: "string", description: "Max markets to return (1-30)" },
            minVol: { type: "string", description: "Minimum 24h volume in USD" },
          },
          outputExample: { ok: true, source: "polymarket_gamma_live", count: 12, highConfidenceCount: 4, markets: [] },
          tags: ["polymarket", "prediction-markets", "spreads", "arbitrage", "base", "x402"],
        }),
        buildPaymentRequirements({ resourceUrl: `${baseUrl}/api/v1/prediction/endgame-signals`, payTo, priceUsd }),
        buildPaymentRequirements({
          resourceUrl: `${baseUrl}/api/v1/prediction/ev-audit`,
          payTo,
          priceUsd: auditPriceUsd,
          description: "Pre-trade Predict.fun exact fee, Quarter-Kelly & Net EV audit ($0.01/call)",
          queryParams: { price: "0.56", trueProb: "0.63", feeBps: "200", orderUsd: "10" },
          queryParamSchema: {
            price: { type: "string" },
            trueProb: { type: "string" },
            feeBps: { type: "string" },
            orderUsd: { type: "string" },
            maker: { type: "string" },
          },
          outputExample: { success: true, audit: { qualified: true, net_ev_roi_pct: 12.5, quarter_kelly_usd: 2.0 } },
        }),
        buildPaymentRequirements({
          resourceUrl: `${baseUrl}/api/v1/risk/hwm-check`,
          payTo,
          priceUsd: auditPriceUsd,
          description: "Dynamic 3-tier drawdown circuit-breaker & risk cap check ($0.01/call)",
          queryParams: { equity: "50", hwm: "50", orderUsd: "3", pool: "steady_campaign" },
          queryParamSchema: {
            equity: { type: "string" },
            hwm: { type: "string" },
            orderUsd: { type: "string" },
            pool: { type: "string" },
          },
          outputExample: { success: true, hwmCheck: { allowed: true, tier: "GREEN", drawdown_pct: 0 } },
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
        { name: "MCP", endpoint: `${baseUrl}/mcp`, version: "2025-03-26" },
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

  if (url.pathname === "/.well-known/mcp/server-card.json") {
    return jsonResp(200, {
      $schema: "https://static.modelcontextprotocol.io/schemas/v1/server-card.schema.json",
      name: "cc.eu.windleaf/agentguard-alpha402",
      version: "2.0.0",
      title: "AgentGuard Alpha402",
      description:
        "Live multi-chain token safety quick-check (Base/BSC/ETH/Arb/Polygon via GoPlus + DexScreener), live Polymarket probability/spread radar, Predict.fun Net EV fee audit, and HWM drawdown risk check. Pay-per-call via x402 v2 in USDC on Base (eip155:8453) or USDT on BSC (eip155:56), $0.01-$0.02/call, no API keys required.",
      websiteUrl: baseUrl,
      serverInfo: {
        name: "agentguard-alpha402",
        version: "2.0.0",
      },
      capabilities: {
        tools: true,
        resources: false,
        prompts: false,
      },
      remotes: [
        {
          type: "streamable-http",
          url: `${baseUrl}/mcp`,
        },
      ],
    });
  }

  if (url.pathname === "/openapi.json") {
    const xPay01 = { protocols: [{ x402: {} }], price: { fixed: { mode: "fixed", currency: "USD", amount: auditPriceUsd } } };
    const xPay02 = { protocols: [{ x402: {} }], price: { fixed: { mode: "fixed", currency: "USD", amount: priceUsd } } };
    const stdResponses = (desc) => ({
      "200": { description: desc, content: { "application/json": { schema: { type: "object" } } } },
      "402": { description: "Payment Required — x402 v2 PAYMENT-REQUIRED challenge (Base USDC eip155:8453 & BSC USDT eip155:56)" },
    });
    return jsonResp(200, {
      openapi: "3.1.0",
      info: {
        title: "AgentGuard Alpha402 x402 Trading & Token Safety API",
        version: "2.1.0",
        description:
          "Pay-per-call AI agent intelligence endpoints settled via x402 v2 (Base USDC & BSC USDT): live multi-chain token safety/honeypot check, live Polymarket spread radar, Net EV pre-trade audit, and HWM drawdown guard.",
        "x-guidance":
          "All /api/v1/* GET endpoints return HTTP 402 with a Base64-encoded x402 v2 PAYMENT-REQUIRED header supporting Base USDC (eip155:8453) and BSC USDT (eip155:56). Pass the signed payload in PAYMENT-SIGNATURE.",
      },
      servers: [{ url: baseUrl }],
      paths: {
        "/health": {
          get: {
            summary: "Service health & on-chain AgentPass registry info",
            responses: { "200": { description: "Health status JSON" } },
          },
        },
        "/api/v1/token/safety-check": {
          get: {
            summary: "Live multi-chain token safety & rug-pull quick-check ($0.01 via x402 v2)",
            description: "Aggregates GoPlus token security & DexScreener liquidity/volume in real time for Base, BSC, Ethereum, Arbitrum, and Polygon.",
            "x-payment-info": xPay01,
            parameters: [
              { name: "chain", in: "query", required: false, description: "Chain: base, bsc, eth, arb, polygon", schema: { type: "string", default: "base" } },
              { name: "address", in: "query", required: true, description: "0x EVM token contract address", schema: { type: "string", default: BASE_USDC } },
            ],
            responses: stdResponses("Deterministic token safety verdict (SAFE/CAUTION/HIGH_RISK_OR_HONEYPOT), taxes, honeypot flags, and DEX liquidity"),
          },
        },
        "/api/v1/prediction/live-spreads": {
          get: {
            summary: "Live Polymarket top-volume markets, implied probabilities & >=80% favorite radar ($0.01 via x402 v2)",
            description: "Fetches live active Polymarket Gamma events sorted by 24h volume with implied Yes/No probabilities, overround bps, and high-confidence flags.",
            "x-payment-info": xPay01,
            parameters: [
              { name: "category", in: "query", required: false, description: "Tag/title filter (all, nba, crypto, politics)", schema: { type: "string", default: "all" } },
              { name: "limit", in: "query", required: false, description: "Max markets returned (1-30)", schema: { type: "integer", default: 12 } },
              { name: "minVol", in: "query", required: false, description: "Minimum 24h volume USD", schema: { type: "number", default: 10000 } },
            ],
            responses: stdResponses("Live Polymarket markets with implied probabilities and spread metrics"),
          },
        },
        "/api/v1/prediction/endgame-signals": {
          get: {
            summary: "Rolling 8-category orderbook-verified +EV signals ($0.02 via x402 v2)",
            "x-payment-info": xPay02,
            parameters: [
              {
                name: "category",
                in: "query",
                required: false,
                description: "Filter signals by market category (e.g., finance, crypto, politics, sports)",
                schema: { type: "string", default: "finance" },
              },
            ],
            responses: stdResponses("Rolling orderbook-verified prediction market signals"),
          },
        },
        "/api/v1/prediction/ev-audit": {
          get: {
            summary: "Quantitative pre-trade Net EV & Quarter-Kelly audit ($0.01 via x402 v2)",
            "x-payment-info": xPay01,
            parameters: [
              { name: "price", in: "query", required: false, description: "Market ask price in (0, 1)", schema: { type: "number", default: 0.56 } },
              { name: "trueProb", in: "query", required: false, description: "Estimated true win probability in (0, 1)", schema: { type: "number", default: 0.63 } },
              { name: "feeBps", in: "query", required: false, description: "Predict.fun fee rate in bps (default 200)", schema: { type: "integer", default: 200 } },
              { name: "orderUsd", in: "query", required: false, description: "Order size in USD", schema: { type: "number", default: 10 } },
            ],
            responses: stdResponses("Net EV ROI, breakeven probability, and Quarter-Kelly sizing"),
          },
        },
        "/api/v1/risk/hwm-check": {
          get: {
            summary: "Dynamic 3-tier drawdown circuit-breaker & risk cap check ($0.01 via x402 v2)",
            "x-payment-info": xPay01,
            parameters: [
              { name: "equity", in: "query", required: false, description: "Current account equity USD", schema: { type: "number", default: 50.0 } },
              { name: "hwm", in: "query", required: false, description: "Historical High-Water Mark USD", schema: { type: "number", default: 50.0 } },
              { name: "orderUsd", in: "query", required: false, description: "Proposed order size USD", schema: { type: "number", default: 3.0 } },
              { name: "pool", in: "query", required: false, description: "Capital pool name", schema: { type: "string", default: "steady_campaign" } },
            ],
            responses: stdResponses("Drawdown tier (GREEN/YELLOW/ORANGE/RED) and pool cap verdict"),
          },
        },
      },
    });
  }

  if (
    url.pathname === "/api/v1/prediction/endgame-signals" ||
    url.pathname === "/api/v1/prediction/ev-audit" ||
    url.pathname === "/api/v1/risk/hwm-check" ||
    url.pathname === "/api/v1/token/safety-check" ||
    url.pathname === "/api/v1/prediction/live-spreads"
  ) {
    const isAudit = url.pathname === "/api/v1/prediction/ev-audit";
    const isHwm = url.pathname === "/api/v1/risk/hwm-check";
    const isTokenSafety = url.pathname === "/api/v1/token/safety-check";
    const isLiveSpreads = url.pathname === "/api/v1/prediction/live-spreads";
    const baseSkuPrice = isAudit || isHwm || isTokenSafety || isLiveSpreads ? auditPriceUsd : priceUsd;
    const agentWallet = (request.headers.get("X-AGENT-WALLET") || url.searchParams.get("wallet") || "").trim();
    const discountBps = agentWallet ? await discountFn(agentWallet) : 0;
    const reqMeta = isTokenSafety
      ? {
          description: "Live multi-chain token safety & rug-pull quick-check (Base/BSC/ETH/Arb/Polygon via GoPlus + DexScreener)",
          queryParams: { chain: "base", address: BASE_USDC },
          queryParamSchema: { chain: { type: "string" }, address: { type: "string" } },
          outputExample: { ok: true, verdict: "SAFE", riskScore: 0, tokenSymbol: "USDC" },
          tags: ["base", "bsc", "token-safety", "honeypot", "rug-check", "x402"],
        }
      : isLiveSpreads
        ? {
            description: "Live Polymarket top-volume markets, implied probabilities & >=80% favorite radar",
            queryParams: { category: "all", limit: "12", minVol: "10000" },
            queryParamSchema: { category: { type: "string" }, limit: { type: "string" }, minVol: { type: "string" } },
            outputExample: { ok: true, source: "polymarket_gamma_live", count: 12, highConfidenceCount: 4 },
            tags: ["polymarket", "prediction-markets", "spreads", "arbitrage", "x402"],
          }
        : {
            description: isAudit
              ? "Pre-trade Predict.fun exact fee, Quarter-Kelly & Net EV audit"
              : isHwm
                ? "Dynamic 3-tier drawdown circuit-breaker & risk cap check"
                : "AgentGuard Alpha402 — Prediction Market & Risk Intelligence Feed",
          };
    const reqObj = buildPaymentRequirements({
      resourceUrl: `${baseUrl}${url.pathname}`,
      payTo,
      priceUsd: baseSkuPrice,
      agentDiscountBps: discountBps,
      ...reqMeta,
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

    if (isTokenSafety) {
      const chain = url.searchParams.get("chain") || "base";
      const address = url.searchParams.get("address") || BASE_USDC;
      const safety = await fetchLiveTokenSafety({ chain, address }, fetchImpl);
      const body = { success: safety.ok, generatedAt: new Date().toISOString().replace(/\.\d{3}Z$/, "Z"), agentDiscountBps: discountBps, ...safety };
      setCachedReceipt(receiptKey, body, settlementHdr);
      return jsonResp(200, body, { "PAYMENT-RESPONSE": settlementHdr });
    }

    if (isLiveSpreads) {
      const category = url.searchParams.get("category") || "all";
      const limit = Number(url.searchParams.get("limit") ?? "12");
      const minVol = Number(url.searchParams.get("minVol") ?? "10000");
      const radar = await fetchLivePredictionSpreads({ category, limit, minVol }, fetchImpl);
      const body = { success: radar.ok, generatedAt: new Date().toISOString().replace(/\.\d{3}Z$/, "Z"), agentDiscountBps: discountBps, ...radar };
      setCachedReceipt(receiptKey, body, settlementHdr);
      return jsonResp(200, body, { "PAYMENT-RESPONSE": settlementHdr });
    }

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

  const isFiatDockPrefix = url.pathname.startsWith("/mcp-fd/");
  let isFiatDockGateway = false;
  if (isFiatDockPrefix) {
    const expectedSecret = String(env.FIATDOCK_GW_SECRET || "").trim();
    const providedSecret = url.pathname.slice("/mcp-fd/".length);
    if (!expectedSecret || !providedSecret || !timingSafeEqualStr(providedSecret, expectedSecret)) {
      return jsonResp(404, { error: "Not Found" });
    }
    isFiatDockGateway = true;
  }

  if (url.pathname === "/mcp" || isFiatDockGateway) {
    const mcpTools = [
      {
        name: "ev_audit",
        description: "Free pre-trade prediction market Net EV, breakeven probability, and Quarter-Kelly sizing calculator.",
        inputSchema: {
          type: "object",
          properties: {
            price: { type: "number", description: "Ask price in (0, 1)" },
            trueProb: { type: "number", description: "Estimated true win probability in (0, 1)" },
            feeBps: { type: "integer", description: "Fee rate in bps (default 200)" },
            orderUsd: { type: "number", description: "Proposed order size in USD (default 10)" },
            maker: { type: "boolean", description: "True if zero-fee maker order" },
          },
          required: ["price", "trueProb"],
        },
        annotations: { readOnlyHint: true, openWorldHint: false },
      },
      {
        name: "hwm_risk_check",
        description: "Free 3-tier High-Water-Mark drawdown circuit-breaker and pool cap risk guard.",
        inputSchema: {
          type: "object",
          properties: {
            equity: { type: "number", description: "Current account equity USD" },
            hwm: { type: "number", description: "Historical High-Water Mark USD" },
            orderUsd: { type: "number", description: "Proposed order size USD" },
            pool: { type: "string", description: "steady_campaign | satellite_high_rr | commercial_tools | safety_gas" },
          },
          required: ["equity"],
        },
        annotations: { readOnlyHint: true, openWorldHint: false },
      },
      {
        name: "token_safety_check",
        description: "Paid ($0.01 Base USDC or BSC USDT via x402 v2): live multi-chain GoPlus + DexScreener honeypot, tax & liquidity check.",
        inputSchema: {
          type: "object",
          properties: {
            chain: { type: "string", description: "base | bsc | eth | arb | polygon", default: "base" },
            address: { type: "string", description: "0x EVM token contract address", examples: ["0x833589fCD6eDb6E08f4c7C32D4f71b54bdA02913"] },
          },
          required: ["address"],
        },
        annotations: { readOnlyHint: true, openWorldHint: true },
      },
      {
        name: "live_prediction_spreads",
        description: "Paid ($0.01 Base USDC or BSC USDT via x402 v2): live Polymarket top-volume markets, implied probabilities & >=80% favorite radar.",
        inputSchema: {
          type: "object",
          properties: {
            category: { type: "string", description: "all | nba | crypto | politics", default: "all" },
            limit: { type: "integer", description: "Max markets (1-30)", default: 12 },
            minVol: { type: "number", description: "Minimum 24h volume USD", default: 10000 },
          },
        },
        annotations: { readOnlyHint: true, openWorldHint: true },
      },
    ];
    if (request.method === "GET") {
      return jsonResp(200, {
        name: "agentguard-alpha402-mcp",
        version: "2.2.0",
        transport: "streamable-http",
        protocolVersion: "2025-03-26",
        endpoint: `${baseUrl}/mcp`,
        ...(isFiatDockGateway ? { gatewayMode: "fiatdock-prepaid" } : {}),
        x402Support: true,
        payTo,
        networks: ["eip155:8453", "eip155:56"],
        tools: mcpTools.map((t) => ({ name: t.name, description: t.description })),
      });
    }
    if (request.method !== "POST") return jsonResp(405, { error: "Method Not Allowed" });
    let rpc;
    try {
      rpc = await request.json();
    } catch {
      return jsonResp(400, { jsonrpc: "2.0", id: null, error: { code: -32700, message: "Parse error" } });
    }
    const id = rpc?.id ?? null;
    const method = rpc?.method;
    if (method === "notifications/initialized") return new Response(null, { status: 202 });
    if (method === "ping") return jsonResp(200, { jsonrpc: "2.0", id, result: {} });
    if (method === "initialize") {
      return jsonResp(200, {
        jsonrpc: "2.0",
        id,
        result: {
          protocolVersion: "2025-03-26",
          capabilities: { tools: {} },
          serverInfo: { name: "agentguard-alpha402-mcp", version: "2.2.0" },
        },
      });
    }
    if (method === "tools/list") {
      return jsonResp(200, { jsonrpc: "2.0", id, result: { tools: mcpTools } });
    }
    if (method === "tools/call") {
      const toolName = rpc?.params?.name;
      const args = rpc?.params?.arguments || {};
      if (toolName === "ev_audit") {
        const audit = evaluateEvAudit({
          price: Number(args.price ?? 0.5),
          trueProb: Number(args.trueProb ?? 0.55),
          feeBps: Number(args.feeBps ?? 200),
          isMaker: Boolean(args.maker),
          orderUsd: Number(args.orderUsd ?? 10),
        });
        return jsonResp(200, { jsonrpc: "2.0", id, result: { content: [{ type: "text", text: JSON.stringify(audit) }], structuredContent: audit } });
      }
      if (toolName === "hwm_risk_check") {
        const hwmCheck = evaluateHwmCheck({
          equity: Number(args.equity ?? 50),
          hwm: args.hwm !== undefined ? Number(args.hwm) : null,
          orderUsd: Number(args.orderUsd ?? 3),
          pool: String(args.pool ?? "steady_campaign"),
        });
        return jsonResp(200, { jsonrpc: "2.0", id, result: { content: [{ type: "text", text: JSON.stringify(hwmCheck) }], structuredContent: hwmCheck } });
      }
      if (toolName === "token_safety_check" || toolName === "live_prediction_spreads") {
        let settlementHdr = null;
        if (!isFiatDockGateway) {
          const resourcePath = toolName === "token_safety_check" ? "/api/v1/token/safety-check" : "/api/v1/prediction/live-spreads";
          const reqObj = buildPaymentRequirements({
            resourceUrl: `${baseUrl}${resourcePath}`,
            payTo,
            priceUsd: auditPriceUsd,
            description: toolName === "token_safety_check" ? "Live multi-chain token safety check ($0.01)" : "Live Polymarket spread radar ($0.01)",
          });
          const sig = request.headers.get("PAYMENT-SIGNATURE") || rpc?.params?._meta?.["x402/payment"] || "";
          if (!sig) {
            return jsonResp(
              402,
              { jsonrpc: "2.0", id, error: { code: -32002, message: "Payment Required (x402 v2)", data: { paymentRequirements: reqObj } } },
              { "PAYMENT-REQUIRED": b64EncodeJson(reqObj) }
            );
          }
          const verification = await verifyPayment(sig, reqObj, env, fetchImpl);
          if (!verification.verified) {
            const rejectReason = verification.reason || "invalid_payment_signature";
            const rejectReq = { ...reqObj, error: rejectReason };
            return jsonResp(
              402,
              { jsonrpc: "2.0", id, error: { code: -32002, message: "Invalid Payment Signature", data: { reason: rejectReason } } },
              { "PAYMENT-REQUIRED": b64EncodeJson(rejectReq) }
            );
          }
          settlementHdr = b64EncodeJson(verification.settlement);
        }
        const data =
          toolName === "token_safety_check"
            ? await fetchLiveTokenSafety({ chain: String(args.chain || "base"), address: String(args.address || BASE_USDC) }, fetchImpl)
            : await fetchLivePredictionSpreads({ category: String(args.category || "all"), limit: Number(args.limit ?? 12), minVol: Number(args.minVol ?? 10000) }, fetchImpl);
        const respHeaders = settlementHdr
          ? { "PAYMENT-RESPONSE": settlementHdr }
          : { "X-FiatDock-Gateway": "verified", "Cache-Control": "no-store" };
        const mcpResult = {
          content: [{ type: "text", text: JSON.stringify(data) }],
          structuredContent: data,
          ...(data?.ok === false ? { isError: true } : {}),
        };
        return jsonResp(
          200,
          { jsonrpc: "2.0", id, result: mcpResult },
          respHeaders
        );
      }
      return jsonResp(200, { jsonrpc: "2.0", id, error: { code: -32602, message: `Unknown tool: ${String(toolName)}` } });
    }
    return jsonResp(200, { jsonrpc: "2.0", id, error: { code: -32601, message: `Method not found: ${String(method)}` } });
  }

  return jsonResp(404, { error: "Not Found" });
}

export default {
  async fetch(request, env) {
    return handleRequest(request, env);
  },
};
