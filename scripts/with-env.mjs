import { spawn } from "node:child_process";
import { existsSync } from "node:fs";

const envFile = existsSync(".env") ? ["--env-file", ".env"] : [];
const child = spawn("uv", ["run", ...envFile, ...process.argv.slice(2)], {
  stdio: "inherit",
});
for (const signal of ["SIGINT", "SIGTERM"]) {
  process.on(signal, () => child.kill(signal));
}
child.on("error", (error) => {
  console.error(error.message);
  process.exitCode = 1;
});
child.on("exit", (code, signal) => {
  process.exitCode = code ?? (signal ? 1 : 0);
});
