import { useEffect, useState } from "react";
import { api, describe, json, type RuntimeState } from "./api";
import { BrowserSite } from "./BrowserSite";
import { bytes } from "./format";

type Connection = {
  process: string | null; local_ip: string; local_port: number; remote_ip: string;
  remote_port: number; peer_mac: string | null; review: string | null;
};
type Packet = {
  process: string | null; id: number; time: number; src: string; dst: string; sport: number; dport: number;
  bytes: number; src_mac: string; dst_mac: string; protocol: string; flags: number; outbound: boolean;
};
type AppUsage = {process: string | null; rx: number; tx: number; packets: number};
type Inspection = {
  app_usage?: AppUsage[]; app_window_s?: number; attribution?: string;
  interface: string; capture: string; reason: string | null; rx: number; tx: number;
  error: string | null; packets: Packet[]; seen_packets: number; watched_apps: string[];
  host: {device: string; mac: string; addresses: string[]; connections: Connection[]; method: string; observed_at: string} | null;
};

function endpoint(ip: string, port: number) { return (ip.includes(":") ? "[" + ip + "]" : ip) + ":" + port; }

export function TrafficInspector({ adapter, site }: {adapter: string; site?: RuntimeState["browser"]}) {
  const [snapshot, setData] = useState<Inspection | null>(null);
  const data = adapter && snapshot?.interface === adapter ? snapshot : null;
  const [error, setError] = useState("");
  const [tab, setTab] = useState("App usage");
  const [query, setQuery] = useState("");
  const [focusApp, setFocusApp] = useState<string | null>(null);
  const [watchName, setWatchName] = useState("");
  const [watchError, setWatchError] = useState("");
  const [saving, setSaving] = useState(false);
  async function watch(name: string, watching: boolean) {
    setSaving(true); setWatchError("");
    try {
      await api("/windows/watch", json("PUT", {process:name, watching}));
      setData(await api<Inspection>("/windows/traffic")); setWatchName("");
    } catch (err) { setWatchError(describe(err)); }
    finally { setSaving(false); }
  }
  useEffect(() => {
    setData(null); setError(""); setQuery(""); setFocusApp(null);
    if (!adapter) return;
    const controller = new AbortController();
    let timer = 0;
    async function refresh() {
      try {
        const result = await api<Inspection>("/windows/traffic", {signal: controller.signal});
        if (!controller.signal.aborted) { setData(result.interface === adapter ? result : null); setError(""); }
      } catch (err) {
        if (!controller.signal.aborted) { setData(null); setError(describe(err)); }
      } finally { if (!controller.signal.aborted) timer = window.setTimeout(refresh, 1800); }
    }
    void refresh();
    return () => { controller.abort(); clearTimeout(timer); };
  }, [adapter]);

  const host = data?.host;
  const filter = query.trim().toLowerCase();
  const matches = (...fields: (string | number | null)[]) => fields.some(value => String(value ?? "").toLowerCase().includes(filter));
  const connections = (host?.connections ?? []).filter(row => matches(row.process, row.local_ip, row.remote_ip, row.peer_mac, row.local_port, row.remote_port, row.review));
  const usage = (data?.app_usage ?? []).filter(row => matches(row.process || "Unattributed"))
    .sort((a, b) => b.rx + b.tx - a.rx - a.tx);
  const total = (data?.app_usage ?? []).reduce((sum, row) => sum + row.rx + row.tx, 0);
  const unmatched = data?.app_usage?.find(row => row.process === null);
  const matchedBytes = total - (unmatched ? unmatched.rx + unmatched.tx : 0);
  const chrome = data?.app_usage?.find(row => row.process?.toLowerCase() === "chrome");
  const packets = (data?.packets ?? []).filter(row =>
    (!focusApp || (row.process || "Unattributed") === focusApp) &&
    matches(row.process || "Unattributed", row.src, row.dst, row.sport, row.dport, row.protocol, row.src_mac, row.dst_mac));
  function selectTab(name: string, app: string | null = null) {
    setTab(name);
    setQuery("");
    setFocusApp(app);
  }
  const peers = new Map<string, {rx: number; tx: number}>();
  for (const p of packets) {
    const ip = p.outbound ? p.dst : p.src;
    const total = peers.get(ip) ?? {rx: 0, tx: 0};
    total[p.outbound ? "tx" : "rx"] += p.bytes;
    peers.set(ip, total);
  }
  return <>
    <BrowserSite site={site} chrome={chrome && data?.app_window_s
      ? { rx: chrome.rx, tx: chrome.tx, seconds: data.app_window_s, adapter } : undefined} />
    <section className="panel inspector" aria-labelledby="inspector-title">
    <div className="section-header"><div><h2 id="inspector-title">Live traffic inspector</h2>
      <p>{adapter ? adapter + " · Windows socket owners and captured frames" : "Choose an adapter under Network activity to start inspecting this computer."}</p></div>
      {data && <span className={"badge " + (data.capture === "ready" ? "on" : "")}>Packet capture · {data.capture}</span>}</div>
    {adapter && <div className="signal-body">
      {error && <p role="alert">{error}</p>}
      <dl className="traffic-identity">
        <div><dt>Device</dt><dd>{host?.device ?? "Waiting for Windows"}</dd></div>
        <div><dt>Adapter MAC</dt><dd>{host?.mac || "Unavailable"}</dd></div>
        <div><dt>Local IP addresses</dt><dd>{host?.addresses.join(", ") || "Unavailable"}</dd></div>
        <div><dt>Since monitoring started</dt><dd>{data ? bytes(data.rx) + " received · " + bytes(data.tx) + " sent" : "Waiting for counters"}</dd></div>
      </dl>
      <div className="inspect-tools"><div className="signal-actions">{["App usage", "Connections", "Packets", "Peer usage"].map(name =>
        <button key={name} type="button" className="secondary" aria-pressed={tab === name} onClick={() => selectTab(name)}>{name}</button>)}</div>
        <label>Filter <input value={query} onChange={event => setQuery(event.target.value)} placeholder={tab === "App usage" ? "App name" : "IP, port or app"} /></label></div>
      {tab === "App usage" ? <>
        {data?.app_usage ? <>
          <p>Last {data.app_window_s} seconds · {bytes(total)} in captured frames
            {total > 0 && <> · {(100 * matchedBytes / total).toFixed(1)}% of bytes matched to apps</>}.
            {" "}Each app includes all its windows, tabs and background activity.</p>
          {data.attribution === "Unavailable"
            ? <p className="review">Waiting for fresh Windows socket data. New frames stay unattributed until it arrives.</p>
            : data.attribution && <p>Windows socket data · {data.attribution}</p>}
          {usage.length ? <div className="table-wrap inspect-scroll"><table className="usage-table">
            <thead><tr><th>Windows app</th><th>Received</th><th>Sent</th><th>Frames</th><th>Share of captured bytes</th></tr></thead>
            <tbody>{usage.map(row => {
              const name = row.process || "Unattributed";
              const percent = total > 0 ? 100 * (row.rx + row.tx) / total : 0;
              return <tr key={row.process ?? ""}>
                <td><button type="button" className="app-link" aria-label={"Inspect packets for " + name}
                  onClick={() => selectTab("Packets", name)}>{name}</button></td>
                <td>{bytes(row.rx)}</td><td>{bytes(row.tx)}</td><td>{row.packets.toLocaleString()}</td>
                <td><div className="usage-share"><progress value={percent} max={100} aria-label={name + " share"} />{percent.toFixed(1)}%</div></td>
              </tr>;
            })}</tbody>
          </table></div> : <p>{query ? "No matching app in this interval." : data.capture === "disabled" ? "Enable host flow capture to measure apps." : "Waiting for captured frames."}</p>}
          {data.app_usage.some(row => !row.process) && <p>Unattributed frames had no unique Windows socket owner when sampled.</p>}
        </> : <p>{data ? "App measurements unavailable from this sensor." : "Waiting for the Windows sensor…"}</p>}
      </> : tab === "Connections" ? <>
        <div className="signal-actions"><label>App to flag <select value={watchName} onChange={e => setWatchName(e.target.value)}>
          <option value="">Choose an observed app</option>{[...new Set(host?.connections.map(row => row.process).filter((s): s is string => !!s))].sort().map(name => <option key={name}>{name}</option>)}
        </select></label><button className="secondary" disabled={!watchName || saving} onClick={() => void watch(watchName,true)}>Flag connections from this app</button>
          {data?.watched_apps.map(name => <button className="secondary" disabled={saving} key={name} onClick={() => void watch(name,false)}>Unflag {name}</button>)}</div>
        {watchError && <p role="alert">{watchError}</p>}
        <p>{data?.error || (host ? host.method + " · " + new Date(host.observed_at).toLocaleTimeString() + " · up to 128 established TCP connections" : "Reading the Windows connection table…")}</p>
        <div className="table-wrap inspect-scroll"><table><thead><tr>{["App", "Local endpoint", "Remote endpoint", "Peer MAC on LAN", "Security context"].map(label => <th key={label}>{label}</th>)}</tr></thead><tbody>
          {connections.map(row => <tr key={[row.local_ip,row.local_port,row.remote_ip,row.remote_port].join("|")}>
            <td>{row.process || "Unknown"}</td><td>{endpoint(row.local_ip,row.local_port)}</td><td>{endpoint(row.remote_ip,row.remote_port)}</td><td>{row.peer_mac || "Unavailable"}</td>
            <td className={row.review || data?.watched_apps.includes(row.process?.toLowerCase() || "") ? "review" : ""}>{[data?.watched_apps.includes(row.process?.toLowerCase() || "") && "Flagged by you", row.review].filter(Boolean).join(" · ") || "No service rule matched"}</td></tr>)}
        </tbody></table></div>{host && !connections.length && <p>No matching established connections in this sample.</p>}
      </> : <>
        {focusApp && <div className="signal-actions"><strong>{focusApp}</strong>
          <button className="secondary" type="button" onClick={() => setFocusApp(null)}>Show all apps</button></div>}
        <p>Showing {packets.length} of {data?.packets.length ?? 0} recent frames, up to 256 from the last minute. MAC addresses identify the local link. Off-network traffic usually shows the router's MAC.</p>
        {tab === "Packets" ? <div className="table-wrap inspect-scroll"><table><thead><tr>{["Time", "App", "Protocol", "Source IP and port", "Destination IP and port", "Frame bytes", "Source MAC", "Destination MAC"].map(label => <th key={label}>{label}</th>)}</tr></thead><tbody>
          {packets.map(p => <tr key={p.id}><td>{new Date(p.time * 1000).toLocaleTimeString()}</td><td>{p.process || "Unattributed"}</td><td>{p.protocol}</td><td>{endpoint(p.src,p.sport)}</td><td>{endpoint(p.dst,p.dport)}</td><td>{p.bytes}</td><td>{p.src_mac || "Unavailable"}</td><td>{p.dst_mac || "Unavailable"}</td></tr>)}
        </tbody></table></div> : <div className="table-wrap inspect-scroll"><table><thead><tr><th>Peer IP</th><th>Received in window</th><th>Sent in window</th></tr></thead><tbody>
          {[...peers].sort((a,b) => b[1].rx+b[1].tx-a[1].rx-a[1].tx).map(([ip,total]) => <tr key={ip}><td>{ip}</td><td>{bytes(total.rx)}</td><td>{bytes(total.tx)}</td></tr>)}
        </tbody></table></div>}
        {data && data.packets.length > 0 && !packets.length && <p>No matching frames remain in the packet list. The app summary covers a separate 30-second window.</p>}
        {!data?.packets.length && <p>{data?.reason?.replaceAll("_"," ") || "Select packet capture when starting the Windows monitor to see individual frames and peer usage."}</p>}
      </>}
    </div>}
  </section>
  </>;
}
