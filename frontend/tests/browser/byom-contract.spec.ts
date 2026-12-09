import { test, expect } from "@playwright/test";
import { execFile, spawn } from "node:child_process";
import { once } from "node:events";
import { promisify } from "node:util";
import { createServer } from "node:http";
import { mkdtemp, rm } from "node:fs/promises";
import { tmpdir } from "node:os";
import { join as pathJoin, resolve } from "node:path";
import { cleanupAccounts, account, backend, chooseSide, join, submit } from "./helpers";

test.afterEach(cleanupAccounts);

test("real Go clients play through the Python backend and return idle", async ({ browser, page, context }) => {
  test.setTimeout(90000);
  const otherContext = await browser.newContext();
  const dir = await mkdtemp(pathJoin(tmpdir(), "bilc-contract-"));
  const executable = pathJoin(dir, "contract");
  const local = createServer((request, response) => {
    request.resume();
    if (request.url === "/api/generate") { response.end("{}"); return; }
    response.writeHead(200, { "Content-Type": "text/event-stream" });
    response.end('data: {"choices":[{"delta":{"content":"Local contract argument"},"finish_reason":"stop"}]}\n\ndata: [DONE]\n\n');
  });
  const clients: ReturnType<typeof startContractClient>[] = [];
  try {
    await promisify(execFile)("go", ["build", "-o", executable, "./tests/contract"], { cwd: resolve("../bilc"), timeout: 60000 });
    await once(local.listen(0, "127.0.0.1"), "listening");
    const address = local.address();
    if (!address || typeof address === "string") throw new Error("No fake model address");
    const modelUrl = `http://127.0.0.1:${address.port}/v1`;

    await account(context);
    await account(otherContext);
    await page.goto("/bilc");
    // A click that lands before hydration can be undone by React's first render, so open it until it stays.
    const twoDevices = page.locator("details").filter({ hasText: "Run two devices on one computer" });
    await expect(async () => {
      if (!await twoDevices.evaluate(details => (details as HTMLDetailsElement).open)) {
        await twoDevices.getByText("Run two devices on one computer", { exact: true }).click();
      }
      await expect(page.locator("details[open] pre").filter({
        hasText: 'export BILC_CONFIG_DIR="$HOME/.bilc-b"',
      })).toHaveCount(2, { timeout: 1000 });
    }).toPass();
    const players = [context, otherContext];
    for (const browserContext of players) {
      const pairing = await browserContext.request.post(`${backend}/v1/bilc/pairing-codes`);
      expect(pairing.ok(), `Pairing code request returned HTTP ${pairing.status()}`).toBe(true);
      const { code } = await pairing.json();
      clients.push(startContractClient(executable, code, modelUrl));
    }

    const waitForIdleDevices = () => Promise.all(players.map(browserContext => expect.poll(async () => {
      const devices = await (await browserContext.request.get(`${backend}/v1/bilc/devices`)).json();
      return devices[0]?.status;
    }, { timeout: 10000 }).toBe("idle")));

    async function playMatch() {
      await waitForIdleDevices();
      const arenas = await (await context.request.get(`${backend}/v1/arenas`)).json();
      const byom = arenas.find((arena: { kind: string }) => arena.kind === "byom").id;
      const other = await otherContext.newPage();
      await join(page, byom);
      await join(other, byom);
      await chooseSide(page, "Con");
      await Promise.all([submit(page), submit(other)]);
      await Promise.all([page, other].map(player =>
        expect(player.getByRole("heading", { name: /why the judge/i })).toBeVisible({ timeout: 15000 }),
      ));
      await expect(page.getByText("Local contract argument", { exact: true })).toHaveCount(4);  // both rounds, both sides
      await waitForIdleDevices();
    }

    await Promise.race([playMatch(), ...clients.map(({ exited }, index) => exited.then(reason => {
      throw new Error(`BILC contract client ${index + 1} stopped before the match checks finished (${reason})`);
    }))]);
  } finally {
    try {
      await Promise.all([page.close(), otherContext.close(), ...clients.map(client => client.stop())]);
    } finally {
      if (local.listening) await new Promise<void>(r => local.close(() => r()));
      await rm(dir, { recursive: true, force: true });
    }
  }
});

function startContractClient(executable: string, code: string, modelUrl: string) {
  const child = spawn(executable, [backend, code, modelUrl], { stdio: "ignore" });
  const exited = new Promise<string>(resolve => {
    child.once("error", (error: NodeJS.ErrnoException) => resolve(error.code ?? "process error"));
    child.once("exit", (code, signal) => resolve(signal ?? `exit code ${code}`));
  });
  return {
    exited,
    async stop() {
      if (!child.kill("SIGTERM")) return;
      const killTimer = setTimeout(() => child.kill("SIGKILL"), 3000);
      try {
        await exited;
      } finally {
        clearTimeout(killTimer);
      }
    },
  };
}
