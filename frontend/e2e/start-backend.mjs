// Starts the API for the end-to-end tests on a throw-away SQLite database with fictional demo data.
// Everything it needs is set here (no .env needed); values are test-only and not real secrets.
import { spawn, spawnSync } from "node:child_process";
import { mkdirSync, rmSync } from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const here = path.dirname(fileURLToPath(import.meta.url));
const backend = path.resolve(here, "../../backend");
const tmp = path.resolve(here, ".tmp");
rmSync(tmp, { recursive: true, force: true });
mkdirSync(tmp, { recursive: true });

export const PORTS = { api: 8100, web: 5174 };
const env = {
  ...process.env,
  DATABASE_URL: `sqlite:///${path.join(tmp, "e2e.db").replaceAll("\\", "/")}`,
  LOG_DIR: path.join(tmp, "logs"),
  RAG_DATA_DIR: path.join(tmp, "rag"),
  JWT_SECRET: "e2e-only-secret-0123456789-0123456789-0123456789",
  DEMO_PASSWORD_HR: "e2e-hr-pass",
  DEMO_PASSWORD_MANAGER: "e2e-manager-pass",
  DEMO_PASSWORD_EMPLOYEE: "e2e-employee-pass",
  DEMO_PASSWORD_CEO: "e2e-ceo-pass",
  CORS_ORIGINS: `http://localhost:${PORTS.web},http://127.0.0.1:${PORTS.web}`,
  RATE_LIMIT_ENABLED: "false",
  SCHEDULER_ENABLED: "false",
  EMAIL_MODE: "outbox",
  LEAVE_AUTO_APPROVE: "false", // every request waits for a human, so the approve step can be tested
  LOG_FORMAT: "text",
  LLM_API_KEY: "",
};

const seed = spawnSync("uv", ["run", "python", "-m", "hrms.seed"], { cwd: backend, env, stdio: "inherit", shell: true });
if (seed.status !== 0) process.exit(seed.status ?? 1);

const api = spawn("uv", ["run", "uvicorn", "api.main:app", "--port", String(PORTS.api)], { cwd: backend, env, stdio: "inherit", shell: true });
const stop = () => { api.kill(); process.exit(0); };
process.on("SIGTERM", stop);
process.on("SIGINT", stop);
api.on("exit", (code) => process.exit(code ?? 0));
