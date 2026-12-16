import { useEffect, useState } from "react";
import { bytes } from "./format";
import { api, describe, type RuntimeState } from "./api";

type ChromeUsage = { rx: number; tx: number; seconds: number; adapter: string };

export function BrowserSite({ site, chrome }: { site?: RuntimeState["browser"]; chrome?: ChromeUsage }) {
  const [token, setToken] = useState("");
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState("");
  const [issued, setIssued] = useState(false);
  useEffect(() => {
    if (site && site.status !== "awaiting") {
      setToken("");
      setIssued(false);
      setMessage("");
    }
  }, [site?.status]);

  async function action(revoke: boolean) {
    setBusy(true);
    setMessage("");
    try {
      if (revoke) {
        await api("/chrome/token", { method: "DELETE" });
        setToken("");
        setIssued(false);
        setMessage("Sharing stopped.");
      } else {
        const result = await api<{token: string}>("/chrome/token", { method: "POST" });
        setToken(result.token);
        setIssued(true);
      }
    } catch (error) { setMessage(describe(error)); }
    finally { setBusy(false); }
  }

  const status = site?.status;
  const waiting = issued || status === "awaiting";
  const descriptions = {
    active: "Focused Chrome tab", dashboard: site?.hostname ? "Last shared Chrome site" : "Waiting for a website in Chrome",
    idle: "No shareable tab in focus", stale: "Chrome stopped reporting",
    disabled: "Site sharing is off", awaiting: "Waiting for the Chrome extension",
  };
  return <section className="panel site-panel" aria-labelledby="site-heading">
    <div className="section-header"><div><h2 id="site-heading">Chrome activity</h2>
      <p>{waiting ? descriptions.awaiting : status ? descriptions[status] : "Waiting for dashboard connection"}</p></div>
      {site?.observed_at && <time>{new Date(site.observed_at).toLocaleTimeString()}</time>}
    </div>
    <div className="signal-body">
      {site?.hostname && <div className="site-reading">
        <strong className="site-host" aria-live="polite">{site.hostname}</strong>
        <span className={"badge " + (status === "active" ? "on" : "")}>
          {status === "active" ? "In focus" : "Last seen"}
        </span>
      </div>}
      {site?.hostname && (site.page ? <div className="page-transfer">
        <p>Selected page · available requests since page load</p>
        <strong>{site.page.measured ? bytes(site.page.transfer_bytes) : "Size unavailable"}</strong>
        <p>Chrome reported a transfer size for {site.page.measured} of {site.page.resources} page requests. Cached items, video streams and third-party resources can be missing.</p>
      </div> : <p>For page transfer sizes, open this site and select <strong>Measure this tab</strong> in the SentinelFusion extension.</p>)}
      {status === "disabled" && <p>To see a website, choose <strong>Start sharing</strong> in the SentinelFusion extension on this dashboard. On the website, choose <strong>Measure this tab</strong> for page sizes.</p>}
      {waiting && <p>In this Chrome profile, open the SentinelFusion extension on the dashboard and choose <strong>Start sharing</strong>. Then switch to a website.</p>}
      {status === "stale" && <p>Chrome has gone quiet. Open the extension and choose <strong>Check connection</strong>.</p>}
      {chrome && <div className="chrome-usage">
        <p>All Chrome tabs and background activity · {chrome.adapter} · last {chrome.seconds} s</p>
        <strong>{bytes(chrome.rx)} received · {bytes(chrome.tx)} sent</strong>
        <p>Only frames Windows matched to Chrome are included.</p>
      </div>}
      <details><summary>Connect Chrome</summary>
        <p>In Windows Chrome, open <code>chrome://extensions</code>, turn on Developer mode and choose Load unpacked. Select the <code>agents/chrome_activity</code> folder. If it is already installed, choose Reload to use version 1.3.0.</p>
        <p>Keep this dashboard open in the same Chrome profile. Open the <strong>SentinelFusion site sharing</strong> extension, choose <strong>Start sharing</strong> and allow tab access when Chrome asks.</p>
        {location.port !== "8000" && <p>Set the extension’s Local port to <code>{location.port || "80"}</code> under Connection options.</p>}
        <p>Sharing reports the focused site on tab changes and about every five seconds. Measure this tab adds page counts and visible transfer sizes about every two seconds. The last observation expires after 90 seconds. Restarting the server ends sharing.</p>
      </details>
      <details className="manual-pairing">
        <summary>Manual pairing options</summary>
        <p>Use this only if Start sharing fails. Creating a token disconnects the current extension. Paste the new token into Connection options in the extension.</p>
        {token && <label className="site-token">Dashboard token<input readOnly type="password" value={token} onFocus={e => e.target.select()} /></label>}
      <div className="signal-actions">
        <button className="secondary" disabled={busy || !site} onClick={() => void action(false)}>{waiting || (status && status !== "disabled") ? "Replace token" : "Create sharing token"}</button>
        {token && <button onClick={async () => {
          try { await navigator.clipboard.writeText(token); setMessage("Token copied."); }
          catch { setMessage("Select the dashboard token and copy it manually."); }
        }}>Copy token</button>}
        </div>
      </details>
      {(waiting || (status && status !== "disabled")) && <div className="signal-actions">
        <button className="secondary" disabled={busy} onClick={() => void action(true)}>Stop site sharing</button>
      </div>}
      {message && <p role="status">{message}</p>}
    </div>
  </section>;
}
