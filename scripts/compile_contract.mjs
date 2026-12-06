#!/usr/bin/env node
/**
 * Compiles src/contracts/Alpha402AgentPass.sol using solc 0.8.24 (Optimizer 200 runs, EVM shanghai)
 * and generates:
 *   1. artifacts/Alpha402AgentPass.build.json  (ABI, bytecode, CREATE2 calldata & predicted BSC address)
 *   2. artifacts/Alpha402AgentPass.standard-input.json (for 1-click BscScan verification)
 */

import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { createRequire } from "node:module";

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const PROJECT_ROOT = path.resolve(__dirname, "..");
const CONTRACT_NAME = process.argv[2] || "Alpha402AgentPass";
const CONTRACT_FILE = `${CONTRACT_NAME}.sol`;
const CONTRACT_PATH = path.join(PROJECT_ROOT, "src", "contracts", CONTRACT_FILE);
const ARTIFACTS_DIR = path.join(PROJECT_ROOT, "artifacts");

// Nick's universal CREATE2 deterministic deployer (live on BSC Mainnet chainId=56)
const CREATE2_DEPLOYER = "0x4e59b44847b379578588920cA78FbF26c0B4956C";
// 32-byte deterministic salt ("alpha402-v1" or "alpha402-v2" zero-padded)
const SALT_HEX =
  CONTRACT_NAME === "Alpha402AgentPassV2"
    ? "0x616c7068613430322d7632000000000000000000000000000000000000000002"
    : "0x616c7068613430322d7631000000000000000000000000000000000000000001";

const require = createRequire(import.meta.url);

function loadSolc() {
  try {
    return require("solc");
  } catch {
    console.error("ERROR: 'solc' module not found. Install locally or run with NODE_PATH pointing to solc@0.8.24.");
    process.exit(1);
  }
}

function main() {
  const solc = loadSolc();
  const source = fs.readFileSync(CONTRACT_PATH, "utf8");

  const standardInput = {
    language: "Solidity",
    sources: {
      [CONTRACT_FILE]: {
        content: source,
      },
    },
    settings: {
      optimizer: {
        enabled: true,
        runs: 200,
      },
      evmVersion: "shanghai",
      outputSelection: {
        "*": {
          "*": ["abi", "evm.bytecode.object", "evm.deployedBytecode.object", "metadata"],
        },
      },
    },
  };

  const output = JSON.parse(solc.compile(JSON.stringify(standardInput)));
  const errors = (output.errors || []).filter((e) => e.severity === "error");
  if (errors.length > 0) {
    console.error("Solidity compilation errors:", JSON.stringify(errors, null, 2));
    process.exit(1);
  }

  const compiled = output.contracts[CONTRACT_FILE][CONTRACT_NAME];
  const bytecode = compiled.evm.bytecode.object;
  if (!bytecode || bytecode.length === 0) {
    console.error("Empty bytecode produced.");
    process.exit(1);
  }

  // Calldata for Nick's CREATE2 deployer is simply: salt (32 bytes) + initCode
  const create2Calldata = SALT_HEX + bytecode;

  fs.mkdirSync(ARTIFACTS_DIR, { recursive: true });
  const buildOut = {
    compilerVersion: solc.version(),
    contractName: CONTRACT_NAME,
    evmVersion: "shanghai",
    optimizerRuns: 200,
    create2Deployer: CREATE2_DEPLOYER,
    salt: SALT_HEX,
    bytecodeBytes: bytecode.length / 2,
    create2Calldata,
    abi: compiled.abi,
  };

  const buildPath = path.join(ARTIFACTS_DIR, `${CONTRACT_NAME}.build.json`);
  const stdInPath = path.join(ARTIFACTS_DIR, `${CONTRACT_NAME}.standard-input.json`);
  fs.writeFileSync(buildPath, JSON.stringify(buildOut, null, 2) + "\n", "utf8");
  fs.writeFileSync(stdInPath, JSON.stringify(standardInput, null, 2) + "\n", "utf8");

  console.log(
    JSON.stringify(
      {
        success: true,
        compilerVersion: buildOut.compilerVersion,
        bytecodeBytes: buildOut.bytecodeBytes,
        create2Deployer: CREATE2_DEPLOYER,
        buildPath,
        standardInputPath: stdInPath,
      },
      null,
      2
    )
  );
}

main();
