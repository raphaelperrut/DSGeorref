// The committed build must be the one of these sources: the server serves it as it is.
import { execFileSync } from "node:child_process";
import { mkdtemp, readdir, readFile, rm } from "node:fs/promises";
import { tmpdir } from "node:os";
import path from "node:path";
import { fileURLToPath } from "node:url";

const root = fileURLToPath(new URL("..", import.meta.url));
const committed = path.join(root, "dist");
const fresh = await mkdtemp(path.join(tmpdir(), "dsgeorref-build-"));
async function contents(folder) {
  const entries = await readdir(folder, { recursive: true, withFileTypes: true });
  const files = entries.filter(entry => entry.isFile()).map(entry => path.join(entry.parentPath, entry.name)).sort();
  return new Map(await Promise.all(files.map(async file => [path.relative(folder, file), await readFile(file)])));
}
try {
  execFileSync("pnpm", ["exec", "tsc", "--noEmit"], { cwd: root, stdio: "inherit" });
  execFileSync("pnpm", ["exec", "vite", "build", "--outDir", fresh, "--emptyOutDir", "--logLevel", "warn"],
    { cwd: root, stdio: "inherit" });
  const [here, there] = [await contents(committed), await contents(fresh)];
  const names = new Set([...here.keys(), ...there.keys()]);
  const stale = [...names].filter(name => !here.get(name)?.equals(there.get(name) ?? Buffer.from("missing")));
  if (stale.length) {
    console.error(`src/frontend/dist is not the build of the sources: ${stale.join(", ")}.\nRun: pnpm run frontend:build`);
    process.exitCode = 1;
  } else console.log("Frontend build: PASS");
} finally { await rm(fresh, { recursive: true, force: true }); }
