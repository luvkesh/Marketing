import { spawnSync } from "node:child_process";
import path from "node:path";
import { fileURLToPath } from "node:url";

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "../..");

/** Runs apps/api/tests/e2e_<name>.py as a module (python -m tests.e2e_<name>), like the e2e specs. */
export function runPy(script, args, env = {}) {
  const mod = script.replace(/\.py$/, "").replaceAll("/", ".");
  const res = spawnSync("uv", ["run", "python", "-m", mod, ...args], {
    cwd: path.join(ROOT, "apps/api"),
    env: { ...process.env, ...env },
    encoding: "utf8",
  });
  if (res.status !== 0) throw new Error(`${script} failed:\n${res.stdout}\n${res.stderr}`);
  return res.stdout.trim();
}
