import { expect, test } from "@playwright/test";
import { randomUUID } from "node:crypto";

test("pairs, displays actual replay events, reconnects and handles denied camera permission", async ({ page }) => {
  const code = process.env.SF_TEST_PAIR;
  if (!code) throw new Error("A one-time code from the isolated test runtime is required.");

  await page.addInitScript(() => {
    const current = window as Window & { cameraRequests: number; activeStream?: WebSocket };
    current.cameraRequests = 0;
    const Socket = WebSocket;
    window.WebSocket = class extends Socket {
      constructor(url: string | URL, protocols?: string | string[]) {
        super(url, protocols);
        current.activeStream = this;
      }
    };
    Object.defineProperty(navigator.mediaDevices, "getUserMedia", {
      configurable: true,
      value: async () => {
        current.cameraRequests++;
        throw new DOMException("Denied by the test fixture", "NotAllowedError");
      },
    });
  });

  await page.goto("/");
  await expect(page.getByRole("heading", { name: "Pair this browser" })).toBeVisible();
  expect(await page.evaluate(() => (window as unknown as { cameraRequests: number }).cameraRequests)).toBe(0);
  await page.getByLabel("Pairing code").fill(code);
  await page.getByRole("button", { name: "Pair browser" }).click();
  await expect(page.getByRole("heading", { name: "Monitoring overview" })).toBeVisible();
  await expect(page.getByText("Connected", { exact: true })).toBeVisible();
  await page.getByRole("button", {name: "Run alert simulation"}).click();
  await expect(page.getByText("Simulation · review suggested")).toBeVisible();
  await page.getByRole("button", {name: "Create phone topic"}).click();
  await expect(page.getByLabel("Subscribe to this topic in ntfy")).toHaveValue(/^sf-[a-f0-9]{32}$/);
  await page.getByRole("button", {name: "Disconnect phone"}).click();
  await expect(page.getByRole("button", {name: "Create phone topic"})).toBeVisible();
  if (process.env.SF_WINDOWS_TEST_ADAPTER) {
    await page.getByRole("button", {name: "Choose Windows adapter"}).click();
    await page.getByRole("combobox", {name: "Windows adapter", exact: true}).selectOption(process.env.SF_WINDOWS_TEST_ADAPTER);
    await page.getByLabel("Score host TCP/UDP flows", {exact: false}).check();
    await page.getByRole("button", {name: "Start Windows monitor"}).click();
    await expect(page.getByRole("button", {name: "Stop Windows monitor"})).toBeVisible();
    const inspector = page.getByRole("region", {name: "Live traffic inspector"});
    await expect(inspector.getByRole("button", {name: "App usage"})).toHaveAttribute("aria-pressed", "true");
    await inspector.getByRole("button", {name: "Connections", exact: true}).click();
    await expect(inspector.getByText(/Windows TCP table/)).toBeVisible({timeout: 25000});
    await inspector.getByRole("button", {name: "Packets", exact:true}).click();
    await expect(inspector.getByRole("columnheader", {name:"Frame bytes"})).toBeVisible();
    await inspector.getByRole("button", {name: "Peer usage"}).click();
    await expect(inspector.getByRole("columnheader", {name:"Received in window"})).toBeVisible();
  }
  const camera = page.getByRole("button", { name: "Start camera" });
  await expect(camera).toBeEnabled();
  await camera.click();
  await expect(page.getByText("Camera permission was denied.")).toBeVisible();
  expect(await page.evaluate(() => (window as unknown as { cameraRequests: number }).cameraRequests)).toBe(1);
  await expect(page.getByRole("img", { name: "Observed receive and transmit rates in bytes per second" })).toBeVisible();
  if (process.env.SF_TEST_CAMERA_FRAMES === "1") {
    await page.evaluate(() => {
      Object.defineProperty(navigator.mediaDevices, "getUserMedia", { configurable: true, value: async () => {
        const canvas = document.createElement("canvas");
        canvas.width = 240;
        canvas.height = 180;
        const ctx = canvas.getContext("2d")!;
        ctx.fillRect(0, 0, 240, 180);
        const media = canvas.captureStream(5);
        const track = media.getVideoTracks()[0];
        const paint = window.setInterval(() => {
          if (track.readyState === "ended") window.clearInterval(paint);
          else ctx.fillRect(0, 0, 240, 180);
        }, 120);
        return media;
      }});
    });
    await camera.click();
    await expect(page.getByText("Camera on", { exact: true })).toBeVisible();
    await expect(page.locator(".camera-footer strong").first()).toHaveText("0", { timeout: 15000 });
    await page.getByRole("button", {name: "Stop camera"}).click();
    await expect(camera).toBeEnabled();
  }

  await page.getByLabel("Data mode").selectOption("replay");
  await expect(page.getByText("No traffic samples yet")).toBeVisible();
  await page.locator("input[type=file]").setInputFiles({
    name: "offline-replay.json", mimeType: "application/json",
    buffer: Buffer.from(JSON.stringify({
      run_id: randomUUID(),
      events: [{ at: "2026-01-01T00:00:00Z", payload: {
        kind: "interface_sample", interface: "isolated-test", interval_s: 2,
        bytes_received: 6400, bytes_sent: 450,
      }}],
    })),
  });
  await expect(page.getByText("3.1 KB/s", { exact: true })).toBeVisible();
  await expect(page.getByRole("row", { name: /Interface sample replay/ })).toBeVisible();
  await page.evaluate(() => (window as unknown as { activeStream?: WebSocket }).activeStream?.close());
  await expect(page.getByText("Disconnected", { exact: true })).toBeVisible();
  await expect(page.getByText("Connected", { exact: true })).toBeVisible();
  await expect(page.getByRole("row", { name: /Interface sample replay/ })).toHaveCount(1);
  if (process.env.SF_TEST_ARCHIVE === "1") {
    if (process.env.SF_TEST_REPORT === "1") {
      const metrics = page.locator(".model-metrics");
      await metrics.locator("summary").click();
      await expect(metrics).toContainText("Detection rate 95.03%");
      await expect(metrics).toContainText("false alarm rate 1.49%");
      await expect(page.getByLabel("Network model").locator("option[value=logistic]")).toHaveCount(0);
    }
    await page.getByRole("button", { name: "Run archived replay" }).click();
    await expect(page.getByText("xgboost scored 6 of 6 archived flows.")).toBeVisible();
    await expect(page.getByRole("row", { name: /Network prediction archive-replay/ })).toHaveCount(6);
    await expect(page.getByText("The held-out archive contains flow features and no interface rate samples.")).toBeVisible();
    if (process.env.SF_TEST_MODELS === "1") {
      for (const id of ["torch-mlp", "local-forest", "xgboost"]) {
        const selection = page.getByLabel("Network model");
        await selection.selectOption(id);
        await expect(selection).toBeEnabled();
        await expect(selection).toHaveValue(id);
        await page.getByRole("button", {name: "Run archived replay"}).click();
        await expect(page.getByText(id + " scored 6 of 6 archived flows.")).toBeVisible();
        await expect(page.getByRole("row", {name: /Network prediction archive-replay/})).toHaveCount(6);
      }
    }
  }
  await page.screenshot({ path: "test-results/replay-dashboard.png", fullPage: true });
  if (process.env.SF_WINDOWS_TEST_ADAPTER) {
    await page.getByLabel("Data mode").selectOption("live");
    await page.getByRole("button", {name: "Stop Windows monitor"}).click();
    await expect(page.getByRole("button", {name: "Choose Windows adapter"})).toBeVisible();
  }
  await page.getByRole("button", {name: "Unpair"}).click();
  await expect(page.getByRole("heading", { name: "Pair this browser" })).toBeVisible();
});
