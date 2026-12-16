import { chromium, expect, test } from "@playwright/test";
import { cp, mkdtemp, readFile, rm, writeFile } from "node:fs/promises";
import { tmpdir } from "node:os";
import { createServer } from "node:http";
import { join } from "node:path";

test("shares a focused site, retains its observation across dashboard and app focus changes, and stops", async () => {
  test.setTimeout(75000);
  const source = process.env.SF_TEST_EXTENSION;
  const code = process.env.SF_TEST_EXTENSION_PAIR;
  test.skip(!source || !code, "Requires a separate one-time code and an unpacked extension.");
  const origin = process.env.SF_TEST_ORIGIN || "http://127.0.0.1:18020";
  const temp = await mkdtemp(join(tmpdir(), "sf-extension-"));
  const extension = join(temp, "extension");
  await cp(source!, extension, {recursive: true});
  // Pregrant the interactive Chrome permission in this disposable automated profile.
  const manifestFile = join(extension, "manifest.json");
  const manifest = JSON.parse(await readFile(manifestFile, "utf8"));
  manifest.permissions.push(...manifest.optional_permissions);
  delete manifest.optional_permissions;
  await writeFile(manifestFile, JSON.stringify(manifest));
  const browser = await chromium.launchPersistentContext(join(temp, "profile"), {
    channel: "chromium", headless: true,
    args: ["--disable-extensions-except=" + extension, "--load-extension=" + extension],
  });
  try {
    const worker = browser.serviceWorkers()[0] ?? await browser.waitForEvent("serviceworker");
    const dashboard = await browser.newPage();
    await dashboard.goto(origin);
    const popup = await browser.newPage();
    const extensionUrl = new URL("popup.html", worker.url()).href;
    await popup.goto(extensionUrl);
    const start = popup.getByRole("button", {name: "Start sharing"});
    await popup.getByText("Connection options").click();
    const otherPort = new URL(origin).port === "8023" ? "8024" : "8023";
    await popup.getByLabel("Local port").fill(otherPort);
    await start.click();
    await expect(popup.getByRole("status")).toHaveText(/Check the local port/);
    await popup.getByLabel("Local port").fill(new URL(origin).port);
    await start.click();
    await expect(popup.getByRole("status")).toHaveText(/Pair this Chrome profile/);
    await dashboard.getByLabel("Pairing code").fill(code!);
    await dashboard.getByRole("button", {name: "Pair browser"}).click();
    await expect(dashboard.getByText("Site sharing is off")).toBeVisible();
    // Denial is simulated because headless Chromium cannot confirm a native permission prompt.
    await popup.evaluate(() => {
      const permissions = (globalThis as unknown as {chrome: {permissions: {request: () => Promise<boolean>}}}).chrome.permissions;
      permissions.request = async () => false;
    });
    await start.click();
    await expect(popup.getByRole("status")).toHaveText(/needs tab permission/);
    await expect(dashboard.getByText("Site sharing is off")).toBeVisible();
    await popup.reload();
    await popup.getByText("Connection options").click();
    await popup.getByLabel("Local port").fill(new URL(origin).port);
    await start.click();
    await expect(popup.getByRole("status")).toHaveText("Sharing is on.");
    await expect(popup.locator("#receiver")).toContainText("Confirmed by " + origin + " at ");
    expect(await popup.getByLabel("Dashboard token").inputValue()).toBe("");
    await expect(dashboard.getByLabel("Dashboard token")).toHaveCount(0);
    // Keep the real local receiver running and interrupt only the disposable worker's transport.
    await worker.evaluate(() => {
      const originalFetch = globalThis.fetch.bind(globalThis);
      const fixture = globalThis as typeof globalThis & {testTransport?: string};
      fixture.testTransport = "offline";
      globalThis.fetch = (input, init) => {
        if (String(input).endsWith("/api/v1/ingest/chrome")) {
          if (fixture.testTransport === "offline") return Promise.reject(new TypeError("offline fixture"));
          if (fixture.testTransport === "unconfirmed") return Promise.resolve(Response.json({}));
        }
        return originalFetch(input, init);
      };
    });
    await popup.reload();
    await expect(popup.getByRole("status")).toContainText("Cannot reach " + origin);
    await expect(popup.locator("#receiver")).toHaveText("Configured dashboard: " + origin);
    const check = popup.getByRole("button", {name: "Check connection"});
    await worker.evaluate(() => { (globalThis as unknown as {testTransport: string}).testTransport = "unconfirmed"; });
    await check.click();
    await expect(popup.getByRole("status")).toContainText("did not confirm the update");
    await worker.evaluate(() => { delete (globalThis as unknown as {testTransport?: string}).testTransport; });
    await check.click();
    await expect(popup.getByRole("status")).toHaveText("Sharing is on.");
    const site = await browser.newPage();
    await site.route("**/*", route => route.fulfill({contentType: "text/html", body: "<title>Fixture</title>"}));
    const activity = dashboard.getByRole("region", {name: "Chrome activity"});
    const readSite = async () => {
      const response = await dashboard.request.get(origin + "/api/v1/state");
      expect(response.ok()).toBeTruthy();
      const {hostname, observed_at, page} = (await response.json()).browser;
      return {hostname, observed_at, page};
    };

    // A separate loopback origin lets headless Chrome exercise real transferSize
    // without granting the extension broad access to test websites.
    const fixture = createServer((_request, response) => {
      response.setHeader("Cache-Control", "no-store");
      response.setHeader("Content-Type", "text/html");
      response.end("<link rel='icon' href='data:,'><title>Measured page</title><main>Local fixture</main>");
    });
    await new Promise<void>(resolve => fixture.listen(0, "127.0.0.1", resolve));
    const address = fixture.address();
    if (!address || typeof address === "string") throw Error("No test port");
    const localPage = await browser.newPage();
    try {
      const siteOrigin = "http://127.0.0.1:" + address.port;
      await localPage.goto(siteOrigin + "/private-path?key=private");
      await localPage.bringToFront();
      await expect.poll(async () => (await readSite()).hostname).toBe("127.0.0.1");
      expect((await readSite()).page).toBeFalsy();
      // A steady tab must refresh even without a navigation event.
      const observed = (await readSite()).observed_at;
      await expect.poll(async () => (await readSite()).observed_at, {timeout: 8500}).not.toEqual(observed);
      expect((await readSite()).page).toBeFalsy();
      // Playwright opens the extension popup as a normal tab. Click its control
      // without focusing that tab, just as Chrome's toolbar popup would behave.
      const measure = popup.locator("#measure");
      await measure.evaluate((button: HTMLButtonElement) => button.click());
      await expect(measure).toHaveText("Stop measuring this tab");
      await expect.poll(async () => (await readSite()).page?.transfer_bytes).toBeGreaterThan(0);
      const initial = (await readSite()).page;
      expect(Object.keys(initial).sort()).toEqual(["measured", "resources", "transfer_bytes"]);
      await expect(popup.locator("#observation")).toContainText("127.0.0.1");
      await expect(popup.locator("#observation")).not.toContainText("private");
      // Fill a deliberately tiny timing buffer. Its first entry gives an
      // independent transferSize for these identical uncached requests.
      const firstSize = await localPage.evaluate(async () => {
        performance.clearResourceTimings();
        performance.setResourceTimingBufferSize(1);
        for (let n = 0; n < 3; n++) await (await fetch("/another-resource")).text();
        const entries = performance.getEntriesByType("resource") as PerformanceResourceTiming[];
        return entries.length === 1 ? entries[0].transferSize : 0;
      });
      expect(firstSize).toBeGreaterThan(0);
      await expect.poll(async () => (await readSite()).page, {timeout: 6000}).toEqual({
        transfer_bytes: initial.transfer_bytes + 3 * firstSize,
        measured: initial.measured + 3, resources: initial.resources + 3
      });
      const refreshed = (await readSite()).page;
      await localPage.evaluate(() => {
        history.pushState({}, "", "/client-side-route?query=private");
        performance.clearResourceTimings();
      });
      await check.evaluate((button: HTMLButtonElement) => button.click());
      await expect(measure).toBeEnabled();
      await expect(popup.locator("#observation")).toContainText(refreshed.transfer_bytes.toLocaleString() + " B");
      expect((await readSite()).page).toEqual(refreshed);
      await dashboard.bringToFront();
      await expect(activity.getByText("Last shared Chrome site", {exact: true})).toBeVisible();
      expect((await readSite()).page).toEqual(refreshed);
      await expect(activity.getByText(/Chrome reported a transfer size/)).toBeVisible();
      await localPage.bringToFront();
      await expect(activity.getByText("Focused Chrome tab", {exact: true})).toBeVisible();
      expect((await readSite()).page).toEqual(refreshed);
      await localPage.evaluate(async () => { await (await fetch("/on-return")).text(); });
      await expect.poll(async () => (await readSite()).page?.transfer_bytes, {timeout: 6000})
        .toEqual(refreshed.transfer_bytes + firstSize);
      await localPage.goto(siteOrigin + "/next-page");
      await expect.poll(async () => (await readSite()).page).toBeFalsy();
      await check.evaluate((button: HTMLButtonElement) => button.click());
      await expect(measure).toHaveText("Measure this tab");
      await measure.evaluate((button: HTMLButtonElement) => button.click());
      await expect.poll(async () => (await readSite()).page?.transfer_bytes).toBeGreaterThan(0);
      await expect(measure).toHaveText("Stop measuring this tab");
      await measure.evaluate((button: HTMLButtonElement) => button.click());
      await expect.poll(async () => (await readSite()).page).toBeFalsy();
      await expect(popup.locator("#observation")).toContainText("Hostname only");
      await localPage.evaluate(async () => { await (await fetch("/after-stop")).text(); });
      const stopped = (await readSite()).observed_at;
      await check.evaluate((button: HTMLButtonElement) => button.click());
      await expect.poll(async () => (await readSite()).observed_at).not.toEqual(stopped);
      expect((await readSite()).page).toBeFalsy();
    } finally {
      await localPage.close();
      fixture.close();
    }
    for (const host of ["www.youtube.com", "example.org"]) {
      await site.bringToFront();
      await site.goto("https://" + host + "/private-path?q=private");
      await expect(activity.getByText(host, {exact: true})).toBeVisible();
      await expect(activity.getByText("Focused Chrome tab", {exact: true})).toBeVisible();
      if (host === "example.org") break;
      await dashboard.bringToFront();
      await expect(activity.getByText("Last shared Chrome site", {exact: true})).toBeVisible();
      await expect(activity.getByText(host, {exact: true})).toBeVisible();
    }

    // Headless Chromium has no second OS app. Simulate that one focus API result
    // while a real tab navigation drives the production extension worker and API.
    await worker.evaluate(() => {
      type TestWindow = {focused: boolean};
      const context = globalThis as unknown as {
        chrome: {windows: {getLastFocused: () => Promise<TestWindow>}};
        unfocusedReads: number;
      };
      const windows = context.chrome.windows;
      const getLastFocused = windows.getLastFocused.bind(windows);
      context.unfocusedReads = 0;
      windows.getLastFocused = async () => {
        const win = await getLastFocused();
        context.unfocusedReads++;
        return {...win, focused: false};
      };
    });
    const original = await readSite();
    expect(original.hostname).toBe("example.org");
    expect(original.observed_at).toBeTruthy();
    const displayedTime = await activity.locator("time").innerText();
    await site.goto("https://other.test/private-path?q=still-private");
    await expect.poll(() => worker.evaluate(() =>
      (globalThis as unknown as {unfocusedReads: number}).unfocusedReads
    )).toBeGreaterThan(0);
    await expect(activity.getByText("Last shared Chrome site", {exact: true})).toBeVisible();
    await expect(activity.getByText("example.org", {exact: true})).toBeVisible();
    await expect(activity.locator("time")).toHaveText(displayedTime);
    expect(await readSite()).toMatchObject(original);
    await popup.bringToFront();
    await popup.getByRole("button", {name: "Stop sharing"}).click();
    await expect(activity.getByText("Site sharing is off")).toBeVisible();
    await expect(activity.getByText("example.org", {exact: true})).toHaveCount(0);
    await expect(activity.locator("time")).toHaveCount(0);
    expect(await readSite()).toMatchObject({hostname: null, observed_at: null});
    await dashboard.bringToFront();
    await expect(dashboard.getByRole("button", {name: "Create sharing token"})).toHaveCount(0);
    await dashboard.getByText("Manual pairing options", {exact: true}).click();
    await dashboard.getByRole("button", {name: "Create sharing token"}).click();
    await browser.grantPermissions(["clipboard-read", "clipboard-write"], {origin});
    await dashboard.getByRole("button", {name: "Copy token"}).click();
    expect((await dashboard.evaluate(() => navigator.clipboard.readText())) === (await dashboard.getByLabel("Dashboard token").inputValue())).toBe(true);
    const beforeReplace = await dashboard.getByLabel("Dashboard token").inputValue();
    await dashboard.getByRole("button", {name: "Replace token"}).click();
    await expect.poll(async () => (await dashboard.getByLabel("Dashboard token").inputValue()) !== beforeReplace).toBe(true);
    const manual = await dashboard.getByLabel("Dashboard token").inputValue();
    await popup.getByText("Connection options").click();
    await popup.getByLabel("Local port").fill(new URL(origin).port);
    await popup.getByLabel("Dashboard token").fill(manual);
    await start.click();
    await expect(popup.getByRole("status")).toHaveText("Sharing is on.");
    await dashboard.getByRole("button", {name: "Stop site sharing"}).click();
    await expect(dashboard.getByText("Site sharing is off")).toBeVisible();
    await popup.reload();
    await expect(popup.getByRole("status")).toContainText("rejected the saved pairing");
    await expect(start).toBeVisible();
    await expect(check).toBeHidden();
    await expect(popup.locator("#receiver")).toBeHidden();
  } finally {
    await browser.close();
    await rm(temp, {recursive: true, force: true});
  }
});
