#!/usr/bin/env node
/**
 * Zero-dependency Node.js (>=22) x402 v2 & BNB Chain .ai AgentPass CLI for Alpha402.
 * Compatible with Binance Agentic Wallet (`baw x402-payment` & `baw contract-call`).
 *
 * Commands:
 *   fetch         --url <endpoint> [--wallet <0x...>] [--signature <PAYMENT-SIGNATURE>]
 *   audit         --base-url <url> --price <p> --true-prob <q> [--maker true|false] [--order-usd <u] [--wallet <0x...>] [--signature <sig>]
 *   pass-calldata --action register|checkin [--agent-id <name.ai>] [--contract <0x...>]
 */

// Verified via solc 0.8.24 methodIdentifiers for Alpha402AgentPass & Alpha402AgentPassV2
const SELECTOR_REGISTER_AGENT = "2d2a9585"; // registerAgent(string)
const SELECTOR_CHECK_IN = "183ff085"; // checkIn()
const DEFAULT_PASS_CONTRACT = "0xafaf97ad02eb23d5184b746a2a0da96a0120bd0a";

function parseArgs(argv) {
  const args = { command: argv[2] || "help" };
  for (let i = 3; i < argv.length; i++) {
    const k = argv[i];
    if (k.startsWith("--")) {
      args[k.slice(2)] = argv[i + 1] ?? "";
      i++;
    }
  }
  return args;
}

function encodeRegisterAgentCalldata(agentId) {
  const clean = String(agentId || "").trim().toLowerCase();
  if (clean.length < 4 || clean.length > 64 || !clean.endsWith(".ai")) {
    throw new Error("Invalid .ai Agent ID (must be 4-64 chars ending with .ai)");
  }
  const strBuf = Buffer.from(clean, "utf8");
  const offsetWord = (32).toString(16).padStart(64, "0");
  const lenWord = strBuf.length.toString(16).padStart(64, "0");
  const paddedLen = Math.ceil(strBuf.length / 32) * 32;
  const dataHex = strBuf.toString("hex").padEnd(paddedLen * 2, "0");
  return `0x${SELECTOR_REGISTER_AGENT}${offsetWord}${lenWord}${dataHex}`;
}

async function runHttpFetch(url, { wallet, signature }) {
  const headers = { Accept: "application/json" };
  if (wallet) headers["X-AGENT-WALLET"] = wallet;
  if (signature) headers["PAYMENT-SIGNATURE"] = signature;

  const res = await fetch(url, { method: "GET", headers });
  const text = await res.text();
  let body;
  try {
    body = JSON.parse(text);
  } catch {
    body = { raw: text };
  }

  console.log(
    JSON.stringify(
      {
        status: res.status,
        paymentRequiredHeader: res.headers.get("payment-required") || null,
        paymentResponseHeader: res.headers.get("payment-response") || null,
        body,
      },
      null,
      2
    )
  );
  process.exit(res.status === 200 || res.status === 402 ? 0 : 1);
}

async function main() {
  const args = parseArgs(process.argv);

  if (args.command === "pass-calldata") {
    const action = (args.action || "register").toLowerCase();
    const contract = args.contract || DEFAULT_PASS_CONTRACT;
    let inputData;
    if (action === "register") {
      inputData = encodeRegisterAgentCalldata(args["agent-id"]);
    } else if (action === "checkin") {
      inputData = `0x${SELECTOR_CHECK_IN}`;
    } else {
      throw new Error(`Unsupported --action: ${action} (use register or checkin)`);
    }
    const previewCmd = `baw contract-call preview --binanceChainId 56 --to ${contract} --value 0 --inputData ${inputData} --json`;
    console.log(
      JSON.stringify(
        {
          success: true,
          action,
          chainId: "56",
          contract,
          valueWei: "0",
          inputData,
          bawPreviewCommand: previewCmd,
        },
        null,
        2
      )
    );
    process.exit(0);
  }

  if (args.command === "audit" && args["base-url"] && args.price && args["true-prob"]) {
    const base = args["base-url"].replace(/\/+$/, "");
    const params = new URLSearchParams({
      price: args.price,
      trueProb: args["true-prob"],
      maker: args.maker || "false",
      orderUsd: args["order-usd"] || "3",
    });
    await runHttpFetch(`${base}/api/v1/prediction/ev-audit?${params.toString()}`, {
      wallet: args.wallet,
      signature: args.signature,
    });
    return;
  }

  if (args.command === "fetch" && args.url) {
    await runHttpFetch(args.url, {
      wallet: args.wallet,
      signature: args.signature,
    });
    return;
  }

  console.log(
    JSON.stringify(
      {
        usage: [
          "node alpha402_cli.mjs fetch --url <endpoint> [--wallet <0x...>] [--signature <PAYMENT-SIGNATURE>]",
          "node alpha402_cli.mjs audit --base-url <url> --price <p> --true-prob <q> [--maker true|false] [--order-usd 3] [--wallet <0x...>] [--signature <sig>]",
          "node alpha402_cli.mjs pass-calldata --action register --agent-id <name.ai> [--contract <0x...>]",
          "node alpha402_cli.mjs pass-calldata --action checkin [--contract <0x...>]",
        ],
      },
      null,
      2
    )
  );
  process.exit(args.command === "help" ? 0 : 1);
}

main().catch((err) => {
  console.error(JSON.stringify({ success: false, error: err.message }));
  process.exit(1);
});
