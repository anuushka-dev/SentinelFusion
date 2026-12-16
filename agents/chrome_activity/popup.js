const form = document.querySelector("#form");
const stopButton = document.querySelector("#stop");
const status = document.querySelector("#status");
const endpoint = document.querySelector("#receiver");
const observation = document.querySelector("#observation");
const check = document.querySelector("#check");
const measurement = document.querySelector("#measurement");
const measure = document.querySelector("#measure");
let request = 0;
async function show(action, fields = {}) {
  const current = ++request;
  observation.hidden = true;
  observation.textContent = "";
  if (action === "status") {
    status.textContent = "Checking dashboard connection…";
    endpoint.hidden = true;
  }
  try {
    const result = await chrome.runtime.sendMessage({action, ...fields});
    if (current !== request) return;
    if (!result || typeof result.configured !== "boolean") throw Error();
    form.hidden = result.configured;
    stopButton.hidden = !result.configured;
    check.hidden = !result.configured;
    measurement.hidden = !result.configured || !!result.error;
    measure.textContent = result.measuring ? "Stop measuring this tab" : "Measure this tab";
    measure.dataset.action = result.measuring ? "unmeasure" : "measure";
    status.textContent = result.error || (result.confirmed ? "Sharing is on." : "Sharing is off.");
    endpoint.textContent = result.confirmed
      ? "Confirmed by " + result.confirmed + " at " + new Date().toLocaleTimeString() + "."
      : result.origin ? "Configured dashboard: " + result.origin : "";
    endpoint.hidden = !endpoint.textContent;
    if (result.confirmed && result.hostname) {
      const page = result.page;
      observation.textContent = result.hostname + (page
        ? (page.measured ? " · " + page.transfer_bytes.toLocaleString() + " B" : " · Size unavailable")
          + " · " + page.measured + " of " + page.resources + " entries with sizes"
        : " · Hostname only");
      observation.hidden = false;
    }
  } catch {
    if (current !== request) return;
    status.textContent = "Cannot check sharing. Reload the extension from chrome://extensions and try again.";
    endpoint.hidden = true;
    check.hidden = false;
    measurement.hidden = true;
  }
}
form.addEventListener("submit", async event => {
  event.preventDefault();
  const start = document.querySelector("#start");
  const token = document.querySelector("#token");
  start.disabled = true;
  try {
    if (!await chrome.permissions.request({permissions: ["tabs"]})) {
      status.textContent = "Chrome needs tab permission to share the active hostname.";
      return;
    }
    const manual = token.value.trim();
    token.value = "";
    await show("start", {port: Number(document.querySelector("#port").value), token: manual});
  } catch {
    status.textContent = "Chrome could not grant tab access. Open the extension to try again.";
  } finally {
    start.disabled = false;
  }
});
stopButton.addEventListener("click", () => show("stop"));
check.addEventListener("click", () => show("status"));
measure.addEventListener("click", async () => {
  measure.disabled = true;
  try { await show(measure.dataset.action); }
  finally { measure.disabled = false; }
});
void show("status");
