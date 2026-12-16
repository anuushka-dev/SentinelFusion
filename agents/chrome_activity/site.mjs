export function observation(tab, port) {
  if (!tab?.active || tab.incognito || !tab.url) return { state: "idle" };
  let url;
  try { url = new URL(tab.url); } catch { return { state: "idle" }; }
  if (!["http:", "https:"].includes(url.protocol)) return { state: "idle" };
  const host = url.hostname.toLowerCase().replace(/\.$/, "");
  if (["localhost", "127.0.0.1"].includes(host) && url.port === String(port)) {
    return { state: "dashboard" };
  }
  if (host.length > 253 || !host.split(".").every(label => /^[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?$/.test(label))) {
    return { state: "idle" };
  }
  return { state: "active", hostname: host };
}
