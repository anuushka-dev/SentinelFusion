import { expect, test } from "@playwright/test";

test("app drill-down isolates exact socket owners and unmatched frames", async ({ page }) => {
  const packets = ["chrome", "chrome-helper", null].map((process, i) => ({
    id: i + 1, time: Date.now() / 1000, process, src: "192.0.2.1", sport: 5100 + i,
    dst: "198.51.100." + (1 + i), dport: 443, outbound: true, bytes: [2048, 1024, 1024][i],
    protocol: "UDP", flags: 0, src_mac: "", dst_mac: "",
  }));
  await page.route("**/api/v1/**", async route => {
    const path = new URL(route.request().url()).pathname;
    if (path.endsWith("/state")) {
      await route.fulfill({json: {
        memory: {used_bytes: 1, total_bytes: 2}, queue: {dropped: 0}, cpu_percent: 0,
        storage: "ready", journal: "wal", vision: "disabled", network: "disabled",
        flows: "ready", windows: "ready", windows_interface: "Wi-Fi", freshness_s: 15,
      }});
    } else if (path.endsWith("/windows/traffic")) {
      await route.fulfill({json: {
        packets, interface: "Wi-Fi", capture: "ready", rx: 0, tx: 4096, watched_apps: [],
        host: null, app_window_s: 30, attribution: "TCP + UDP",
        app_usage: packets.map(p => ({process: p.process, rx: 0, tx: p.bytes, packets: 1})),
      }});
    } else if (path.endsWith("/events") || path.endsWith("/alerts")) {
      await route.fulfill({json: {events: [], cursor: "0", oldest_cursor: "0"}});
    } else {
      await route.fulfill({status: 503, json: {}});
    }
  });
  await page.routeWebSocket("**/api/v1/stream?**", () => {});
  await page.goto("/");
  const panel = page.getByRole("region", {name: "Live traffic inspector"});
  const rows = panel.locator("tbody tr");
  const button = (name: string) => panel.getByRole("button", {name, exact: true});
  await expect(panel.getByText(/4.0 KiB in captured frames/)).toBeVisible();
  await expect(panel.getByText(/75.0% of bytes matched to apps/)).toBeVisible();
  const site = page.getByRole("region", {name: "Chrome activity"});
  await expect(site.getByText(/All Chrome tabs and background activity/)).toBeVisible();
  await expect(site.getByText("0 B received · 2.0 KiB sent")).toBeVisible();
  await page.setViewportSize({width:390, height:844});
  await expect.poll(() => page.evaluate(() => document.documentElement.scrollWidth - innerWidth)).toBe(0);
  await page.setViewportSize({width:1280, height:800});
  await expect(rows.first()).toContainText("2.0 KiB");
  await expect(rows.first()).toContainText("50.0%");
  await button("Inspect packets for chrome").click();
  await expect(rows).toHaveCount(1);
  await expect(rows).toContainText(["198.51.100.1:443"]);
  await button("Show all apps").click();
  await expect(rows).toHaveCount(3);
  await button("App usage").click();
  await button("Inspect packets for Unattributed").click();
  await expect(rows).toHaveCount(1);
  await expect(rows).toContainText(["198.51.100.3:443"]);
  await panel.getByLabel("Filter").fill("5101");
  await expect(rows).toHaveCount(0);
  await expect(panel.getByText(/No matching frames remain/)).toBeVisible();
  await button("Show all apps").click();
  await expect(rows).toContainText(["chrome-helper"]);
  await page.getByLabel("Data mode").selectOption("replay");
  await expect(panel).toHaveCount(0);
  await expect(site).toHaveCount(0);
});

