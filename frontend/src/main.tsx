import { useCallback, useEffect, useRef, useState, type FormEvent } from "react";
import { createRoot } from "react-dom/client";
import { api, describe, json, type ArchiveReplay, type EvaluationCounts, type InterfaceSample, type Mode, type Models, type TimelineItem } from "./api";
import { Camera } from "./Camera";
import { WindowsMonitor } from "./WindowsMonitor";
import { TrafficInspector } from "./TrafficInspector";
import { AlertControls } from "./AlertControls";
import { useMonitor } from "./useMonitor";
import "./style.css";

const labels: Record<string, string> = {
  interface_sample: "Interface sample",
  intrusion_prediction: "Network prediction",
  person_count: "Person count",
  sensor_status: "Sensor status",
  alert: "Alert",
  service_observation: "Service review",
  watched_app: "Watched app",
  flow_observation: "Flow observation",
};

const modelNames: Record<string, string> = {
  xgboost: "Pretrained · project XGBoost",
  "torch-mlp": "Experimental · PyTorch MLP",
  "local-forest": "Local · trained forest",
  logistic: "Baseline · logistic regression",
};

function formatRate(rate: number | null) {
  if (rate === null) return "—";
  if (rate < 1024) return rate.toFixed() + " B/s";
  if (rate < 1024 ** 2) return (rate / 1024).toFixed(1) + " KB/s";
  return (rate / 1024 ** 2).toFixed(1) + " MB/s";
}

function displayTime(value: string) {
  return new Intl.DateTimeFormat(undefined, { hour: "2-digit", minute: "2-digit", second: "2-digit" }).format(new Date(value));
}

function TrafficChart({ samples, emptyHint }: { samples: InterfaceSample[]; emptyHint: string }) {
  const element = useRef<HTMLCanvasElement>(null);
  useEffect(() => {
    const node = element.current;
    const context = node?.getContext("2d");
    if (!node || !context || !samples.length) return;
    function draw() {
      if (!node || !context) return;
      const width = node.clientWidth;
      const height = node.clientHeight;
      const ratio = window.devicePixelRatio || 1;
      node.width = Math.round(width * ratio);
      node.height = Math.round(height * ratio);
      context.setTransform(ratio, 0, 0, ratio, 0, 0);
      const padding = 12;
      const graphHeight = height - padding * 2;
      const maximum = Math.max(1, ...samples.flatMap(s => [s.bytes_received / s.interval_s, s.bytes_sent / s.interval_s]));
      context.strokeStyle = "#27363a";
      context.lineWidth = 1;
      for (let row = 0; row < 5; row++) {
        const y = padding + row * graphHeight / 4;
        context.beginPath();
        context.moveTo(0, y);
        context.lineTo(width, y);
        context.stroke();
      }
      const series = [
        { color: "#63e4ab", get: (s: InterfaceSample) => s.bytes_received / s.interval_s },
        { color: "#79aef8", get: (s: InterfaceSample) => s.bytes_sent / s.interval_s }
      ];
      for (const line of series) {
        context.strokeStyle = line.color;
        context.fillStyle = line.color;
        context.lineWidth = 2;
        context.beginPath();
        samples.forEach((sample, index) => {
          const x = padding + index * (width - padding * 2) / Math.max(1, samples.length - 1);
          const y = height - padding - line.get(sample) / maximum * graphHeight;
          if (index === 0) context.moveTo(x, y);
          else context.lineTo(x, y);
          if (samples.length === 1) context.fillRect(x - 2, y - 2, 4, 4);
        });
        context.stroke();
      }
    }
    draw();
    const observer = new ResizeObserver(draw);
    observer.observe(node);
    return () => observer.disconnect();
  }, [samples]);

  if (!samples.length) return <div className="chart-empty"><span aria-hidden="true">⌁</span><strong>No traffic samples yet</strong><small>{emptyHint}</small></div>;
  return <canvas ref={element} className="traffic-chart" role="img" aria-label="Observed receive and transmit rates in bytes per second" />;
}

function observationTime(value: string) {
  return new Date(value).toLocaleString(undefined, {dateStyle: "medium", timeStyle: "medium"});
}

function Timeline({ items }: { items: TimelineItem[] }) {
  return items.length === 0 ? <p className="empty-row">No events for this mode.</p> : <div className="table-wrap"><table>
    <thead><tr><th>Time</th><th>Event</th><th>Source</th><th>Observation</th></tr></thead>
    <tbody>{items.slice(0, 35).map(({ cursor, event }) => {
      const p = event.payload;
      const description =
        p.kind === "alert" ? p.explanation :
        p.kind === "service_observation" ? "Established connection to remote port " + p.remote_port :
        p.kind === "watched_app" ? "Established connection from an app marked for review" :
        p.kind === "intrusion_prediction" ? (p.review_only ? "Limited evidence · " + evidenceReason(p.review_only) + " · " : "") +
          (p.is_intrusion ? "Flagged · " : "Below threshold · ") + Math.round(p.score * 100) + "% · " + p.model_id :
        p.kind === "person_count" ? String(p.count) + " people" :
        p.kind === "interface_sample" ? formatRate(p.bytes_received / p.interval_s) + " received" :
        p.kind === "sensor_status" ? p.state + " · " + p.reason.replaceAll("_", " ") :
        `${p.protocol ?? "Flow"} · port ${p.features.destination_port} · ${p.features.packets_forward} forward / ${p.features.packets_backward} return packets · ${(p.features.duration_us / 1000).toFixed(1)} ms`;
      return <tr key={cursor}><td>{observationTime(event.observed_at)}</td><td>{labels[p.kind]}</td><td>{event.source_id}</td><td>{description}</td></tr>;
    })}</tbody>
  </table></div>;
}

function ArchiveMetrics({counts}: {counts: EvaluationCounts}) {
  const {tn, fp, fn, tp} = counts;
  const rate = (num: number, denom: number) => denom ? (100 * num / denom).toFixed(2) + "%" : "Unavailable";
  return <details className="model-metrics">
    <summary>Archived test results · {(tn + fp + fn + tp).toLocaleString()} labeled flows</summary>
    <p>Detection rate {rate(tp, tp + fn)} · precision {rate(tp, tp + fp)} · false alarm rate {rate(fp, tn + fp)}</p>
    <p>{tp.toLocaleString()} detected · {fn.toLocaleString()} missed · {fp.toLocaleString()} false alarms · {tn.toLocaleString()} correctly ignored.</p>
    <p>Includes the packet evidence check before alert cooldown. Accuracy on this laptop’s current traffic is unknown.</p>
  </details>;
}

function evidenceReason(reason: string) {
  return reason === "single_packet" ? "Only one packet was observed" : "No elapsed time was measured";
}

function App() {
  const [paired, setPaired] = useState(false);
  const [checking, setChecking] = useState(true);
  const [mode, setMode] = useState<Mode>("live");
  const [code, setCode] = useState("");
  const [notice, setNotice] = useState("");
  const [models, setModels] = useState<Models | null>(null);
  const [replayRun, setReplayRun] = useState<ArchiveReplay | null>(null);
  const [startingReplay, setStartingReplay] = useState(false);
  const [switchingModel, setSwitchingModel] = useState(false);
  const [interfaceKey, setInterfaceKey] = useState("");
  const unpair = useCallback(() => {
    setPaired(false);
    setReplayRun(null);
  }, []);
  const { timeline, alertHistory, state, now, connection } = useMonitor(mode, paired, unpair);

  useEffect(() => {
    api("/state").then(() => setPaired(true)).catch(() => undefined).finally(() => setChecking(false));
  }, []);

  useEffect(() => {
    if (paired) api<Models>("/models").then(setModels).catch(() => setModels(null));
    else setModels(null);
  }, [paired, state?.network_model]);

  async function pair(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    try {
      await api("/session", json("POST", { code }));
      setCode("");
      setNotice("");
      setPaired(true);
    } catch (error) {
      setNotice(describe(error));
    }
  }

  async function changeModel(modelId: string) {
    setSwitchingModel(true);
    try {
      await api("/models/network", json("PUT", { model_id: modelId }));
      setModels(await api<Models>("/models"));
      setNotice("");
    } catch (error) {
      setNotice(describe(error));
    } finally {
      setSwitchingModel(false);
    }
  }

  async function replayArchive() {
    setStartingReplay(true);
    setNotice("");
    setMode("replay");
    try {
      setReplayRun(await api<ArchiveReplay>("/replay/archived", { method: "POST" }));
    } catch (error) {
      setNotice(describe(error));
    } finally {
      setStartingReplay(false);
    }
  }

  const selectedRun = mode === "replay" ? replayRun : null;
  const visibleEvents = selectedRun ? timeline.filter(item => item.event.replay_run_id === selectedRun.run_id) : timeline;
  const predictionCount = selectedRun ? visibleEvents.filter(item => item.event.payload.kind === "intrusion_prediction").length : 0;
  const interfaces = new Map<string, string>();
  for (const { event } of visibleEvents) {
    if (event.payload.kind === "interface_sample") interfaces.set(event.source_id + "/" + event.payload.interface, event.source_id + " · " + event.payload.interface);
  }
  const preferredInterface = mode === "live" && state?.windows_interface ? "windows-sensor/" + state.windows_interface : undefined;
  const activeInterface = interfaces.has(interfaceKey) ? interfaceKey : preferredInterface ??
    [...interfaces.keys()].find(key => key.startsWith("windows-sensor/")) ?? [...interfaces.keys()][0];
  const latestInterface = visibleEvents.find(({ event }) => event.payload.kind === "interface_sample" && event.source_id + "/" + event.payload.interface === activeInterface)?.event;
  const sample = latestInterface?.payload.kind === "interface_sample" ? latestInterface.payload : undefined;
  const sourceStale = mode === "live" && (!state || !latestInterface || connection !== "Connected"
    || (latestInterface.source_id === "windows-sensor" && state.windows !== "ready")
    || (latestInterface.source_id === "wsl-counter" && state.network !== "ready")
    || now - Date.parse(latestInterface.observed_at) > state.freshness_s * 1000);
  const samples: InterfaceSample[] = [];
  if (!sourceStale && latestInterface) {
    let previous = latestInterface;
    for (const {event} of visibleEvents) {
      const reading = event.payload;
      if (reading.kind !== "interface_sample" || event.source_id !== latestInterface.source_id ||
          reading.interface !== sample?.interface) continue;
      const gap = Date.parse(previous.observed_at) - Date.parse(event.observed_at);
      if (mode === "live" && (gap < 0 || gap > 2500)) break;
      samples.unshift(reading);
      if (samples.length === 32) break;
      previous = event;
    }
  }
  const latestPerson = visibleEvents.find(item => item.event.payload.kind === "person_count")?.event;
  const person = latestPerson?.payload.kind === "person_count" ? latestPerson.payload : undefined;
  const stalePerson = !state || !latestPerson || now - Date.parse(latestPerson.observed_at) > state.freshness_s * 1000;
  const alerts = (selectedRun ? alertHistory.filter(item => item.event.replay_run_id === selectedRun.run_id) : alertHistory).slice(0, 5);
  const scored = visibleEvents.find(({event}) => {
    if (event.payload.kind !== "intrusion_prediction") return false;
    if (mode === "replay") return true;
    if (!state || connection !== "Connected" || !["ready", "degraded"].includes(state.flows)) return false;
    const age = now - Date.parse(event.observed_at);
    return event.payload.model_id === state.network_model && age >= -2000 && age <= state.freshness_s * 1000;
  })?.event;
  const result = scored?.payload.kind === "intrusion_prediction" ? scored.payload : null;
  const flow = result && visibleEvents.find(({event}) => event.event_id === result.flow_id)?.event.payload;
  const archiveCounts = models?.selected ? models.archive_counts?.[models.selected] : undefined;
  const pendingReview = visibleEvents.filter(({event}) => {
    const p = event.payload;
    return p.kind === "intrusion_prediction" && p.review_only && p.is_intrusion
      && p.model_id === models?.selected;
  });
  const sensorsDisabled = state?.network === "disabled" && state.windows === "disabled";

  return <>
    <header className="topbar">
      <a className="brand" href="/" aria-label="SentinelFusion home"><span className="brandmark"><i /><i /><i /></span>Sentinel<span>Fusion</span></a>
      {paired && <div className="header-actions">
        <span className={"badge " + (connection === "Connected" ? "on" : "")}><i />{connection}</span>
        <button className="secondary" onClick={() => {
          void api("/session", { method: "DELETE" }).then(unpair).catch(error => setNotice(describe(error)));
        }}>Unpair</button>
      </div>}
    </header>
    {!paired ? <main className="pair-page">
      <form className="panel pair-panel" onSubmit={pair}>
        <h1>Pair this browser</h1>
        <p>On Windows, open <strong>Start SentinelFusion Wi-Fi.cmd</strong> in the project folder. Enter the one-time code from its window within ten minutes.</p>
        <p>For an existing Ubuntu session, run <code>bash scripts/run-local.sh pair</code> from the project folder.</p>
        <label htmlFor="pair-code">Pairing code</label>
        <input id="pair-code" type="password" autoComplete="off" value={code} onChange={event => setCode(event.target.value)} required />
        {notice && <p className="inline-error" role="alert">{notice}</p>}
        <button disabled={checking || !code} type="submit">Pair browser</button>
      </form>
    </main> : <main className="dashboard">
      <div className="page-heading">
        <div><p className="section-label">LOCAL MONITOR</p><h1>Monitoring overview</h1></div>
        <label className="mode-control">Data mode
          <select value={mode} onChange={event => setMode(event.target.value as Mode)}>
            <option value="live">Live observations</option><option value="replay">Offline replay</option>
          </select>
        </label>
      </div>
      {notice && <p className="inline-error" role="alert">{notice}</p>}
      {mode === "live" && sensorsDisabled && <div className="replay-controls panel">
        <p>Choose a Windows adapter under Network activity to start live measurements.</p>
      </div>}
      {mode === "replay" && <div className="replay-controls panel">
        <p role="status">{startingReplay ? "Loading held-out flows…" : selectedRun
          ? `${selectedRun.model_id} scored ${predictionCount} of ${selectedRun.queued} archived flows.`
          : "Score archived flows or open your own replay file."}</p>
        <div className="replay-actions">
          <button type="button" disabled={startingReplay} onClick={() => void replayArchive()}>Run archived replay</button>
          {selectedRun && <button type="button" className="secondary" disabled={startingReplay} onClick={() => setReplayRun(null)}>Show replay history</button>}
          <label className="file-label">Load replay JSON<input type="file" disabled={startingReplay} accept="application/json,.json"
            onChange={event => {
              const file = event.target.files?.[0];
              event.target.value = "";
              if (!file) return;
              if (file.size > 64 * 1024) { setNotice("Replay is limited to 64 KiB."); return; }
              void file.text().then(body => api("/replay", { method: "POST", body, headers: { "Content-Type": "application/json" } }))
                .then(() => { setNotice(""); setReplayRun(null); }).catch(error => setNotice(describe(error)));
            }} /></label>
        </div>
      </div>}
      <div className="summary">
        <div className="panel metric"><span>{mode === "live" ? "All apps · Received" : "Replay · Received"}</span><strong>{formatRate(sample && !sourceStale ? sample.bytes_received / sample.interval_s : null)}</strong><small>{sample ? latestInterface?.source_id + (sourceStale ? " · stale" : " · " + sample.interface) : "Awaiting interface samples"}</small></div>
        <div className="panel metric"><span>{mode === "live" ? "All apps · Sent" : "Replay · Sent"}</span><strong>{formatRate(sample && !sourceStale ? sample.bytes_sent / sample.interval_s : null)}</strong><small>{sample ? latestInterface?.source_id + (sourceStale ? " · stale" : " · " + sample.interface) : "Awaiting interface samples"}</small></div>
        <div className="panel metric"><span>CPU usage</span><strong>{state ? Math.round(state.cpu_percent) + "%" : "—"}</strong><small>WSL host</small></div>
        <div className="panel metric"><span>Memory usage</span><strong>{state ? Math.round(100 * state.memory.used_bytes / state.memory.total_bytes) + "%" : "—"}</strong><small>{state?.gpu ? (state.gpu.reserved_bytes / 1024 ** 2).toFixed() + " MiB GPU reserved" : "WSL host"}</small></div>
      </div>

      <div className="panels">
        <section className="panel traffic-panel" aria-labelledby="traffic-heading">
          <div className="section-header"><div><h2 id="traffic-heading">Network activity</h2><p>{sample ? sample.interface + (mode === "live" ? " · All apps and background services" : " · Recorded data") : "Observed interface throughput"}</p></div>
            <span className={"badge " + (sample && !sourceStale ? "on" : "")}>{sourceStale && sample ? "Stale" : mode === "replay" ? "Replay" : (latestInterface?.source_id === "windows-sensor" ? state?.windows : state?.network) ?? "Unavailable"}</span></div>
          <TrafficChart samples={samples} emptyHint={sourceStale && sample
            ? "The last sample is out of date. Waiting for fresh adapter counters."
            : selectedRun
            ? "The held-out archive contains flow features and no interface rate samples."
            : mode === "live" && sensorsDisabled ? "Enable an authorized sensor to see measured rates."
              : "Interface observations appear here when a sensor reports."} />
          <div className="legend"><span><i className="receive" /> Received</span><span><i className="send" /> Transmitted</span>
            {latestInterface && !sourceStale && <span>Last sample {displayTime(latestInterface.observed_at)}</span>}
            {interfaces.size > 1 && <label>Interface <select value={activeInterface} onChange={event => setInterfaceKey(event.target.value)}>{[...interfaces].map(([key, name]) => <option key={key} value={key}>{name}</option>)}</select></label>}</div>
          {mode === "live" && state?.windows_controls && <WindowsMonitor state={state} />}
        </section>
        {mode === "live" && <TrafficInspector adapter={state?.windows_interface ?? ""} site={state?.browser} />}
        <section className="panel inference-panel" aria-labelledby="inference-heading">
          <div className="section-header"><div><h2 id="inference-heading">Intrusion detection</h2><p>{mode === "live" ? "Model review of completed flows" : "Offline flow classification"}</p></div>
            <span className="badge">{mode === "live" ? state?.flows ?? "Waiting" : "Replay"}</span></div>
          <div className="signal-body">
            <label className="model-select">Network model
              <select disabled={switchingModel || startingReplay || !models?.network.length} value={models?.selected ?? ""} onChange={event => void changeModel(event.target.value)}>
                <option value="" disabled>{models?.network.length ? "Select a model" : "No models found"}</option>
                {models?.network.filter(model => model.model_id !== "logistic" || models.selected === "logistic").map(model => <option key={model.model_id} value={model.model_id} disabled={model.release === "experimental" && !models.allow_experimental}>{modelNames[model.model_id] ?? model.model_id}</option>)}
              </select>
            </label>
            {models?.selected === "logistic" && <p className="review">This baseline missed most attacks in the archived test. Select Pretrained · project XGBoost for monitoring.</p>}
            {archiveCounts && <ArchiveMetrics counts={archiveCounts} />}
            {result && scored ? <div className={"flow-result " + (result.is_intrusion ? "flagged" : "")}>
              <strong>{result.review_only ? "Limited evidence" : result.is_intrusion ? "Review suggested" : "Below threshold"}</strong>
              <p>Last scored at {displayTime(scored.observed_at)} by {result.model_id} · {scored.source_id}</p>
              <p>Model score {(100 * result.score).toFixed(1)}% · threshold {(100 * result.threshold).toFixed(1)}%</p>
              {flow?.kind === "flow_observation" && <p>{flow.protocol ?? "Flow"} · port {flow.features.destination_port} · {flow.features.packets_forward} forward / {flow.features.packets_backward} return packets · {(flow.features.duration_us / 1000).toFixed(1)} ms</p>}
              {result.review_only
                ? <p>{evidenceReason(result.review_only)}. No automatic alert for this flow.</p>
                : result.is_intrusion && <p className="review">This score alone cannot establish an intrusion.</p>}
            </div> : <p>{mode === "replay" ? "Run archived replay to inspect model decisions." : state && ["ready", "degraded"].includes(state.flows) ? "Waiting for a fresh score from the selected model." : "Awaiting a flow sensor. Windows adapter rates and Chrome hostnames do not supply the packet counts needed for scoring."}</p>}
            {pendingReview.length > 0 && <details className="review-list">
              <summary>Limited evidence · {pendingReview.length} flagged in loaded history</summary>
              <p>These scores crossed the model threshold. They need manual review and did not trigger automatic alerts.</p>
              <ul>{pendingReview.map(({cursor, event}) => event.payload.kind === "intrusion_prediction" && event.payload.review_only &&
                <li key={cursor}>{observationTime(event.observed_at)} · {evidenceReason(event.payload.review_only)} · {(100 * event.payload.score).toFixed(1)}%</li>
              )}</ul>
            </details>}
            {mode === "live" && state?.flow_reason && <p>{state.flow_reason === "windows_dumpcap_missing"
              ? "Windows flow scoring needs Wireshark’s Dumpcap, plus Npcap. Adapter rates are available separately."
              : "Flow sensor · " + state.flow_reason.replaceAll("_", " ")}</p>}
            {models && !models.allow_experimental && <p>Use <code>bash scripts/run-local.sh live</code> to enable all installed model choices.</p>}
          </div>
        </section>
        {mode === "live" ? <Camera available={state?.vision === "ready"} disabled={state?.vision === "disabled"} latest={person} stale={stalePerson} /> :
          <section className="panel replay-person"><h2>Replay person count</h2><strong>{person?.count ?? "—"}</strong><p>Counts from the selected replay mode.</p></section>}
        <section className="panel alerts-panel" aria-labelledby="alerts-heading">
          <div className="section-header"><div><h2 id="alerts-heading">Recent alerts</h2><p>{mode === "live" ? "Saved observations · model flags need review" : "Replay events"}</p></div></div>
          {alerts.length ? <ul className="alert-list">{alerts.map(item => item.event.payload.kind === "alert" && <li key={item.cursor}>
            <span className="alert-dot" /><div><strong>{item.event.payload.category === "correlated" ? "Correlated observation" : item.event.payload.category === "service_review" ? "Service needs review" : item.event.payload.category === "app_review" ? "Watched app connected" : "Model flag for review"}</strong><p>{item.event.payload.explanation}</p>
              {item.event.payload.score !== null && <p>Model score {(item.event.payload.score * 100).toFixed(1)}% · {item.event.source_id}</p>}
            </div><time>{observationTime(item.event.observed_at)}</time>
          </li>)}</ul> : <p className="empty-row">No alerts in the loaded history.</p>}
        </section>
        <section className="panel runtime-panel" aria-labelledby="runtime-heading">
          <div className="section-header"><div><h2 id="runtime-heading">Runtime status</h2><p>Local services</p></div></div>
          <dl className="health-list">
            <div><dt>Windows sensor</dt><dd>{state?.windows ?? "Unavailable"}</dd></div>
            <div><dt>Flow capture</dt><dd>{state?.flows ?? "Unavailable"}</dd></div>
            <div><dt>Vision runtime</dt><dd>{state?.vision_device?.toUpperCase() ?? state?.vision ?? "Unavailable"}</dd></div>
            <div><dt>Correlation</dt><dd>{state?.correlation ?? "Unavailable"}</dd></div>
            <div><dt>Storage</dt><dd>{state ? state.storage + " · " + state.journal.toUpperCase() : "Unavailable"}</dd></div>
            <div><dt>Queue drops</dt><dd>{state?.queue.dropped ?? "—"}</dd></div>
          </dl>
        </section>
      </div>
      {mode === "live" && <AlertControls />}
      <section className="panel event-panel" aria-labelledby="events-heading">
        <div className="section-header"><div><h2 id="events-heading">Event history</h2><p>{mode === "replay" ? "Offline replay" : "Recorded sensor history"}</p></div></div>
        <Timeline items={visibleEvents} />
      </section>
    </main>}
  </>;
}

createRoot(document.getElementById("root")!).render(<App />);
