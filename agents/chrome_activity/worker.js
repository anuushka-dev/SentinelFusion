import { readPageTotals } from "./meter.mjs";
import { observation } from "./site.mjs";

const storage = chrome.storage.session;
const alarm = "site-sharing";
let pending = Promise.resolve();
let refreshTimer;
const validToken = value => typeof value === "string" && /^[a-zA-Z0-9_-]{32,96}$/.test(value);

async function pairFromTab(port) {
  const origins = ["http://127.0.0.1:" + port, "http://localhost:" + port];
  const tabs = await chrome.tabs.query({url: ["http://127.0.0.1/*", "http://localhost/*"]});
  const candidates = tabs.filter(tab => !tab.incognito && Number.isInteger(tab.id) &&
    tab.title === "SentinelFusion | Local monitor" && origins.some(origin => tab.url === origin + "/"));
  const window = await chrome.windows.getLastFocused();
  const foreground = candidates.filter(tab => tab.active && tab.windowId === window.id);
  const choices = foreground.length === 1 ? foreground : candidates;
  if (!choices.length) {
    throw Error("Open the SentinelFusion dashboard in this Chrome profile. Check the local port in Connection options.");
  }
  if (new Set(choices.map(tab => tab.url)).size > 1) {
    throw Error("Open the extension from the dashboard tab you want to share with.");
  }
  const tab = choices[0];
  const origin = new URL(tab.url).origin;
  // This top-frame isolated world has tab-origin cookies and private extension results.
  // Neither the operator cookie nor the ingest token is passed through page scripts or the clipboard.
  let reply;
  try {
    const [frame] = await chrome.scripting.executeScript({
      target: {tabId: tab.id, frameIds: [0]}, world: "ISOLATED", args: [origin],
      func: async expectedOrigin => {
        if (location.href !== expectedOrigin + "/" || document.title !== "SentinelFusion | Local monitor") return {};
        const response = await fetch("/api/v1/chrome/token", {
          method: "POST", mode: "same-origin", credentials: "same-origin",
          redirect: "error", cache: "no-store", signal: AbortSignal.timeout(3500)
        });
        if (!response.ok) return {status: response.status};
        return {token: (await response.json()).token};
      }
    });
    reply = frame?.result;
  } catch { /* Show a recoverable local pairing error. */ }
  if (reply?.status === 401) {
    throw Error("Pair this Chrome profile in the local dashboard, then choose Start sharing again.");
  }
  if (!validToken(reply?.token)) {
    throw Error("Could not pair with the open dashboard. Try again or enter a dashboard token in Connection options.");
  }
  return {origin, port, token: reply.token};
}

function receiver(session) {
  const {port, origin = "http://127.0.0.1:" + port} = session;
  if (!Number.isInteger(port) || port < 1024 || port > 65535 ||
      !["http://127.0.0.1:" + port, "http://localhost:" + port].includes(origin) ||
      !validToken(session.token)) return null;
  return origin;
}

async function send(session, body) {
  const origin = receiver(session);
  if (!origin) throw Error("Invalid local dashboard pairing. Choose Start sharing again.");
  let response;
  try {
    response = await fetch(origin + "/api/v1/ingest/chrome", {
      method: "POST", redirect: "error", credentials: "omit", cache: "no-store",
      headers: {"Content-Type": "application/json", Authorization: "Bearer " + session.token},
      body: JSON.stringify(body), signal: AbortSignal.timeout(3500)
    });
  } catch {
    throw Error("Cannot reach " + origin + ". Check that the local dashboard is running.");
  }
  if (response.status === 401) {
    const message = origin + " rejected the saved pairing. Open the paired dashboard and choose Start sharing again.";
    await reset(message);
    throw Error(message);
  }
  if (!response.ok) throw Error("The local dashboard rejected the update (" + response.status + ").");
  const receipt = await response.json().catch(() => null);
  if (receipt?.accepted !== true) throw Error(origin + " did not confirm the update. Check the local port.");
}

async function endMeasurement() {
  const {measurement} = await storage.get("measurement");
  if (!measurement) return;
  await storage.remove("measurement");
  try {
    await chrome.scripting.executeScript({
      target: {tabId: measurement.tabId, documentIds: [measurement.documentId]},
      world: "ISOLATED", func: () => globalThis.__sfPageMeter?.stop()
    });
  } catch { /* Closed, navigated or revoked. The observer also has a short local lease. */ }
}

async function reset(reason = "") {
  clearTimeout(refreshTimer);
  await storage.remove(["session", "pairingError"]);
  if (reason) await storage.set({pairingError: reason});
  await chrome.alarms.clear(alarm);
  await chrome.action.setBadgeText({text: ""});
  await endMeasurement();
}

async function update(action) {
  clearTimeout(refreshTimer);
  const {session} = await storage.get("session");
  if (!session) return null;
  const origin = receiver(session);
  if (!origin || !await chrome.permissions.contains({permissions: ["tabs"]})) {
    const reason = "Choose Start sharing again to pair the dashboard and allow tab access.";
    await reset(reason);
    if (origin) await send(session, {state: "stopped"}).catch(() => {});
    throw Error(reason);
  }
  try {
    const body = await reportObservation(session, action);
    await chrome.action.setBadgeText({text: "ON"});
    // Events report focus changes immediately. Also recover missed events while
    // the worker is awake. The alarm wakes a suspended worker independently.
    refreshTimer = setTimeout(changed, body.page ? 2000 : 5000);
    return {confirmed: origin, measuring: Boolean(body.page), hostname: body.hostname, page: body.page};
  } catch (error) {
    if ((await storage.get("session")).session) {
      await chrome.action.setBadgeText({text: "?"});
      refreshTimer = setTimeout(changed, 5000);
    }
    throw error;
  }
}

async function reportObservation(session, action) {
  const win = await chrome.windows.getLastFocused();
  if (action === "unmeasure") await endMeasurement();
  if (!win.focused && !win.incognito) {
    if (action === "measure") throw Error("Open the extension from a focused website.");
    const body = {state: "dashboard"};
    await send(session, body);
    return body;
  }
  const [tab] = win.focused && !win.incognito
    ? await chrome.tabs.query({active: true, windowId: win.id}) : [];
  const body = observation(tab, session.port);
  const {measurement} = await storage.get("measurement");
  const requested = action === "measure";
  if (requested && body.state !== "active") {
    throw Error("Choose Measure this tab from the website you want to measure.");
  }
  if (body.state === "active" && (requested || measurement?.tabId === tab.id)) {
    if (requested) await endMeasurement();
    // Same-document navigation can change the URL. Never follow a selection
    // into a different document, even when the hostname is identical.
    const target = requested ? {tabId: tab.id, frameIds: [0]}
      : {tabId: tab.id, documentIds: [measurement.documentId]};
    try {
      const [frame] = await chrome.scripting.executeScript({
        target, world: "ISOLATED", args: [body.hostname, requested], func: readPageTotals
      });
      if (!frame?.documentId || !frame.result) throw Error("Document changed");
      if (frame.result.hidden) {
        if (requested) throw Error("Page is hidden");
      } else {
        if (requested) await storage.set({measurement: {tabId: tab.id, documentId: frame.documentId}});
        body.page = frame.result;
      }
    } catch {
      await endMeasurement();
      if (requested) throw Error("Chrome could not measure this page. Reopen the extension on the website.");
    }
  }
  await send(session, body);
  return body;
}

function serial(work) {
  const result = pending.then(work);
  pending = result.catch(() => {});
  return result;
}

let scheduled = false;
let lastUpdate = 0;
function changed() {
  if (scheduled) return;
  scheduled = true;
  // Coalesce fast switches and page events below the limit of 50 ingests per 10 s.
  setTimeout(() => {
    void serial(async () => {
      scheduled = false;
      lastUpdate = Date.now();
      await update();
    }).catch(() => {});
  }, Math.max(0, 250 - (Date.now() - lastUpdate)));
}
chrome.tabs.onActivated.addListener(changed);
chrome.tabs.onRemoved.addListener(tabId => {
  void serial(async () => {
    const {measurement} = await storage.get("measurement");
    if (measurement?.tabId === tabId) await storage.remove("measurement");
  }).catch(() => {});
});
chrome.tabs.onUpdated.addListener((_id, change, tab) => {
  if (tab.active && (change.url || change.status === "complete")) changed();
});
chrome.windows.onFocusChanged.addListener(changed);
chrome.permissions.onRemoved.addListener(removed => {
  if (removed.permissions?.includes("tabs")) changed();
});
chrome.alarms.onAlarm.addListener(item => { if (item.name === alarm) changed(); });
chrome.runtime.onMessage.addListener((message, sender, respond) => {
  if (sender.id !== chrome.runtime.id || sender.url !== chrome.runtime.getURL("popup.html")) return;
  serial(async () => {
    let result = null;
    if (message.action === "start") {
      if (!await chrome.permissions.contains({permissions: ["tabs"]})) throw Error("Allow tab access to start sharing.");
      if (!Number.isInteger(message.port) || message.port < 1024 || message.port > 65535) throw Error("Enter a local port between 1024 and 65535.");
      if (message.token && !validToken(message.token)) throw Error("Check the token from your paired dashboard.");
      const session = message.token
        ? {port: message.port, token: message.token} : await pairFromTab(message.port);
      await endMeasurement();
      await storage.remove("pairingError");
      await storage.set({session});
      try {
        result = await update();
        await chrome.alarms.create(alarm, {periodInMinutes: 0.5});
      } catch (error) { await reset(); throw error; }
    } else if (["status", "measure", "unmeasure"].includes(message.action)) {
      result = await update(message.action);
    } else if (message.action === "stop") {
      const {session} = await storage.get("session");
      await reset();
      if (session) await send(session, {state: "stopped"});
    }
    return {...result, configured: Boolean(result), error: (await storage.get("pairingError")).pairingError};
  }).then(respond, async error => {
    const {session} = await storage.get("session");
    respond({configured: Boolean(session), origin: session ? receiver(session) : null, error: error.message});
  });
  return true;
});
