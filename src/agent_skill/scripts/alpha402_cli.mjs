#!/usr/bin/env node
/**
 * Zero-dependency Node.js (>=22) x402 v2 client for Alpha402 Paid Prediction Signals API.
 * Compatible with Binance Agentic Wallet (`baw x402-payment preview` / `sign`).
 */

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

async function main() {
  const args = parseArgs(process.argv);
  if (args.command !== "fetch" || !args.url) {
    console.log(
      JSON.stringify(
        {
          usage: "node alpha402_cli.mjs fetch --url <endpoint> [--signature <PAYMENT-SIGNATURE>]",
        },
        null,
        2
      )
    );
    process.exit(args.command === "help" ? 0 : 1);
  }

  const headers = { Accept: "application/json" };
  if (args.signature) {
    headers["PAYMENT-SIGNATURE"] = args.signature;
  }

  const res = await fetch(args.url, { method: "GET", headers });
  const text = await res.text();
  let body;
  try {
    body = JSON.parse(text);
  } catch {
    body = { raw: text };
  }

  const out = {
    status: res.status,
    paymentRequiredHeader: res.headers.get("payment-required") || null,
    paymentResponseHeader: res.headers.get("payment-response") || null,
    body,
  };
  console.log(JSON.stringify(out, null, 2));
  process.exit(res.status === 200 || res.status === 402 ? 0 : 1);
}

main().catch((err) => {
  console.error(JSON.stringify({ success: false, error: err.message }));
  process.exit(1);
});
