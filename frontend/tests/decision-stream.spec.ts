import {test, expect, type WebSocketRoute} from "@playwright/test";

test("live site messages and low-evidence decisions stay separate from alerts", async ({page}) => {
  let live: WebSocketRoute | undefined;
  const browser = {status: "disabled", hostname: null, page: null, observed_at: null};
  const observed = new Date().toISOString();
  await page.route("**/api/v1/**", async route => {
    const url = new URL(route.request().url());
    if (url.pathname.endsWith("/state")) {
      await route.fulfill({json: {
        browser, memory:{used_bytes:0, total_bytes:1}, queue:{dropped:0}, cpu_percent:1,
        windows:"ready", flows:"ready", network:"disabled", network_model:"xgboost",
        vision:"disabled", storage:"ready", journal:"wal", freshness_s:60,
      }});
    } else if (url.pathname.endsWith("/models")) {
      await route.fulfill({json: {selected:"xgboost", network:[{model_id:"xgboost",release:"validated"}]}});
    } else if (url.pathname.endsWith("/events") || url.pathname.endsWith("/alerts")) {
      await route.fulfill({json: {events:[], cursor:"0", oldest_cursor:"0"}});
    } else {
      await route.fulfill({status:503, json:{}});
    }
  });
  await page.routeWebSocket("**/api/v1/stream?**", socket => {
    if (new URL(socket.url()).searchParams.get("watch_site") === "true") live = socket;
  });
  await page.goto("/");
  await expect.poll(()=>Boolean(live)).toBe(true);
  // The polling fixture always reports disabled, so this name can only come from the stream.
  live!.send(JSON.stringify({type:"browser", browser:{
    status:"active", hostname:"observed.example", observed_at:observed, page:null,
  }}));
  const site = page.getByRole("region",{name:"Chrome activity"});
  await expect(site.getByText("observed.example")).toBeVisible();
  live!.send(JSON.stringify({type:"browser",browser}));
  await expect(site.getByText("observed.example")).toHaveCount(0);
  const prediction = {kind:"intrusion_prediction", model_id:"xgboost", flow_id:"flow",
    score:0.81, threshold:0.53, is_intrusion:true, review_only:"single_packet", inference_ms:0.3};
  const event = {event_id:"test-1",mode:"live",source_id:"test",observed_at:observed,payload:prediction};
  live!.send(JSON.stringify({type:"events",cursor:"1",oldest_cursor:"1",events:[{event,cursor:"1"}]}));
  await expect(page.getByText("Only one packet was observed. No automatic alert for this flow.")).toBeVisible();
  await page.locator(".review-list summary").click();
  await expect(page.locator(".review-list li")).toContainText("81.0%");
  await expect(page.getByRole("region",{name:"Recent alerts"}).getByRole("listitem")).toHaveCount(0);
  await page.getByLabel("Data mode").selectOption("replay");
  await expect(site).toHaveCount(0);
  await expect(page.locator(".review-list")).toHaveCount(0);
});
