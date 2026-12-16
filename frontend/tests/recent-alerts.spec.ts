import { expect, test, type WebSocketRoute } from "@playwright/test";

function observation(cursor: number, explanation?: string) {
  return {
    cursor: String(cursor),
    event: {
      event_id: "test-" + cursor, source_id: "test-source", mode: "live", replay_run_id: null,
      observed_at: "2026-01-01T00:00:00Z",
      payload: explanation
        ? { kind: "alert", category: "service_review", severity: "warning", score: null, explanation }
        : { kind: "sensor_status", state: "ready", reason: "traffic-" + cursor, component: "test" },
    },
  };
}

test("recent alerts survive a busy timeline, respect retention, and stay in their mode", async ({ page }) => {
  const stored = observation(1, "Stored service alert");
  const incoming = observation(202, "New service alert");
  let liveSocket: WebSocketRoute | undefined;
  await page.route("**/api/v1/**", async route => {
    const url = new URL(route.request().url());
    const live = url.searchParams.get("mode") === "live";
    if (url.pathname.endsWith("/state")) {
      await route.fulfill({ json: {
        memory: { used_bytes: 1, total_bytes: 2 }, queue: { dropped: 0 }, cpu_percent: 0,
        storage: "ready", journal: "wal", vision: "disabled", network: "disabled",
        flows: "disabled", windows: "disabled", freshness_s: 15,
      } });
    } else if (url.pathname.endsWith("/alerts")) {
      await route.fulfill({ json: { events: live ? [stored] : [], cursor: "201", oldest_cursor: "1" } });
    } else if (url.pathname.endsWith("/events")) {
      const events = live ? Array.from({ length: 100 }, (_, i) => observation(201 - i)) : [];
      await route.fulfill({ json: { events, cursor: "201", oldest_cursor: "1" } });
    } else {
      await route.fulfill({ status: 503, json: {} });
    }
  });
  await page.routeWebSocket("**/api/v1/stream?**", socket => {
    if (new URL(socket.url()).searchParams.get("mode") === "live") liveSocket = socket;
  });
  await page.goto("/");
  const alerts = page.getByRole("region", { name: "Recent alerts" });
  const timeline = page.getByRole("region", { name: "Event history" });
  await expect(alerts.getByText("Stored service alert")).toBeVisible();
  await expect.poll(() => Boolean(liveSocket)).toBe(true);
  const send = (events: ReturnType<typeof observation>[], oldest = "1") =>
    liveSocket!.send(JSON.stringify({ type: "events", events, cursor: events.at(-1)!.cursor, oldest_cursor: oldest }));
  send([incoming]);
  send([incoming]);
  for (const start of [203, 303]) {
    send(Array.from({ length: 100 }, (_, i) => observation(start + i)));
  }
  await expect(timeline.getByText("ready · traffic-402", { exact: true })).toBeVisible();
  await expect(alerts.getByRole("listitem")).toHaveCount(2);
  await expect(alerts.getByRole("listitem").first()).toContainText("New service alert");
  send([observation(403)], "2");
  await expect(alerts.getByText("Stored service alert")).toHaveCount(0);
  await expect(alerts.getByText("New service alert")).toBeVisible();
  await page.getByLabel("Data mode").selectOption("replay");
  await expect(alerts.getByText("Replay events")).toBeVisible();
  await expect(alerts.getByRole("listitem")).toHaveCount(0);
});
