/** Ports and environment of the isolated E2E stack (never the dev stack on 8545/8000/5173). */
import path from "node:path";
import { fileURLToPath } from "node:url";

export const WEB_DIR = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
export const REPO_DIR = path.resolve(WEB_DIR, "..");
export const BACKEND_DIR = path.join(REPO_DIR, "backend");
export const CONTRACTS_DIR = path.join(REPO_DIR, "contracts");

export const ANVIL_PORT = 8550;
export const API_PORT = 8001;
export const ENGINE_PORT = 8101; // the dev engine uses 8100
export const WEB_PORT = 5174;
export const DEPLOYMENTS_FILE = "./deployments/e2e.json"; // relative to contracts/ (forge fs_permissions)
export const E2E_DB = "citrus_e2e";

export const BACKEND_ENV = {
  CITRUS_DATABASE_URL: `postgresql+psycopg://citrus:citrus@127.0.0.1:5432/${E2E_DB}`,
  CITRUS_RPC_URL: `http://127.0.0.1:${ANVIL_PORT}`,
  CITRUS_DEPLOYMENTS_FILE: path.join(CONTRACTS_DIR, DEPLOYMENTS_FILE),
  CITRUS_SIWE_DOMAIN: `localhost:${WEB_PORT}`,
  CITRUS_SIWE_URI: `http://localhost:${WEB_PORT}`,
  CITRUS_POLL_INTERVAL_SECONDS: "0.5",
  CITRUS_ENGINE_URL: `http://127.0.0.1:${ENGINE_PORT}`,
};

const home = process.env.USERPROFILE ?? process.env.HOME ?? "";
const exe = process.platform === "win32" ? ".exe" : "";
export const foundryBin = (name: string) => path.join(home, ".foundry", "bin", name + exe);
export const uvBin = () => path.join(home, ".local", "bin", "uv" + exe);
export const cargoBin = () => path.join(home, ".cargo", "bin", "cargo" + exe);
export const ENGINE_DIR = path.join(REPO_DIR, "engine");
