/**
 * Boots the chain side of the E2E stack: a fresh Anvil, DeployLocal (M1 seed: TREE-0001 at the
 * producer), a fresh `citrus_e2e` database and a following indexer. Playwright's webServer starts the
 * API and Vite on the E2E ports. Returns the teardown.
 */
import { type ChildProcess, execFileSync, spawn } from "node:child_process";
import { existsSync, mkdirSync, openSync, rmSync } from "node:fs";
import net from "node:net";
import path from "node:path";

import {
  ANVIL_PORT,
  BACKEND_DIR,
  BACKEND_ENV,
  CONTRACTS_DIR,
  DEPLOYMENTS_FILE,
  E2E_DB,
  ENGINE_DIR,
  ENGINE_PORT,
  cargoBin,
  foundryBin,
  uvBin,
} from "./env";

async function waitForPort(port: number, timeoutMs = 20_000): Promise<void> {
  const deadline = Date.now() + timeoutMs;
  while (Date.now() < deadline) {
    const open = await new Promise<boolean>((resolve) => {
      const socket = net.connect(port, "127.0.0.1", () => {
        socket.end();
        resolve(true);
      });
      socket.on("error", () => resolve(false));
    });
    if (open) return;
    await new Promise((r) => setTimeout(r, 200));
  }
  throw new Error(`port ${port} did not open`);
}

function killTree(child: ChildProcess | undefined) {
  if (!child?.pid) return;
  if (process.platform === "win32") {
    // `uv run` starts python as a child: kill the whole tree.
    try {
      execFileSync("taskkill", ["/PID", String(child.pid), "/T", "/F"], { stdio: "ignore" });
    } catch {
      /* already gone */
    }
  } else {
    child.kill("SIGTERM");
  }
}

const run = (cmd: string, args: string[], cwd: string, env: Record<string, string> = {}) =>
  execFileSync(cmd, args, { cwd, env: { ...process.env, ...env }, stdio: "pipe" });

export default async function globalSetup() {
  const anvil = spawn(foundryBin("anvil"), ["--port", String(ANVIL_PORT), "--accounts", "20", "--silent"], {
    stdio: "ignore",
  });
  let indexer: ChildProcess | undefined;
  let engine: ChildProcess | undefined;
  let settler: ChildProcess | undefined;
  try {
    await waitForPort(ANVIL_PORT);
    run(
      foundryBin("forge"),
      [
        "script",
        "script/DeployLocal.s.sol",
        "--rpc-url",
        BACKEND_ENV.CITRUS_RPC_URL,
        "--broadcast",
        "--quiet",
      ],
      CONTRACTS_DIR,
      { DEPLOYMENTS_FILE, SEED: "true" },
    );

    // Fresh database for every run.
    const psql = (sql: string) =>
      run(
        "docker",
        ["exec", "citrusrwa-postgres-1", "psql", "-U", "citrus", "-d", "citrus", "-c", sql],
        CONTRACTS_DIR,
      );
    psql(`DROP DATABASE IF EXISTS ${E2E_DB} WITH (FORCE)`);
    psql(`CREATE DATABASE ${E2E_DB} OWNER citrus`);
    run(uvBin(), ["run", "citrus", "db-upgrade"], BACKEND_DIR, BACKEND_ENV);
    run(uvBin(), ["run", "citrus", "seed"], BACKEND_DIR, BACKEND_ENV);
    // Index once up front: tests must not start before the deployment is projected.
    run(uvBin(), ["run", "citrus", "index"], BACKEND_DIR, BACKEND_ENV);

    // The indexer log ends up next to the test results, for debugging a failed run.
    mkdirSync(path.join(CONTRACTS_DIR, "..", "web", "test-results"), { recursive: true });
    const log = openSync(path.join(CONTRACTS_DIR, "..", "web", "test-results", "e2e-indexer.log"), "w");
    indexer = spawn(uvBin(), ["run", "citrus", "index", "--follow"], {
      cwd: BACKEND_DIR,
      env: { ...process.env, ...BACKEND_ENV },
      stdio: ["ignore", log, log],
    });

    // M7.5: the matching engine (its own port and the E2E database) and the exchange operator.
    run(cargoBin(), ["build", "--quiet"], ENGINE_DIR);
    const results = path.join(CONTRACTS_DIR, "..", "web", "test-results");
    const engineLog = openSync(path.join(results, "e2e-engine.log"), "w");
    engine = spawn(
      path.join(
        ENGINE_DIR,
        "target",
        "debug",
        "citrus-engine" + (process.platform === "win32" ? ".exe" : ""),
      ),
      [],
      {
        cwd: ENGINE_DIR,
        env: {
          ...process.env,
          CITRUS_ENGINE_BIND: `127.0.0.1:${ENGINE_PORT}`,
          CITRUS_ENGINE_DATABASE_URL: `postgresql://citrus:citrus@127.0.0.1:5432/${E2E_DB}`,
          CITRUS_DEPLOYMENTS_FILE: BACKEND_ENV.CITRUS_DEPLOYMENTS_FILE,
          CITRUS_CHAIN_ID: "31337",
        },
        stdio: ["ignore", engineLog, engineLog],
      },
    );
    await waitForPort(ENGINE_PORT, 60_000);
    const settleLog = openSync(path.join(results, "e2e-settle.log"), "w");
    settler = spawn(uvBin(), ["run", "citrus", "settle", "--follow"], {
      cwd: BACKEND_DIR,
      env: { ...process.env, ...BACKEND_ENV },
      stdio: ["ignore", settleLog, settleLog],
    });
  } catch (error) {
    killTree(settler);
    killTree(engine);
    killTree(indexer);
    killTree(anvil);
    throw error;
  }

  return async () => {
    killTree(settler);
    killTree(engine);
    killTree(indexer);
    killTree(anvil);
    const deployments = path.join(CONTRACTS_DIR, DEPLOYMENTS_FILE);
    if (existsSync(deployments)) rmSync(deployments);
  };
}
