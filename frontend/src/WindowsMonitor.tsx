import { useState } from "react";
import { api, describe, json, type RuntimeState } from "./api";

export function WindowsMonitor({ state }: { state: RuntimeState }) {
  const [names, setNames] = useState<string[]>([]);
  const [adapter, setAdapter] = useState("");
  const [flows, setFlows] = useState(false);
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState("");
  async function act(action: "choose" | "start" | "stop") {
    setBusy(true);
    setNotice("");
    try {
      if (action === "choose") {
        const result = await api<{interfaces: string[]}>("/windows/interfaces");
        setNames(result.interfaces);
        setAdapter("");
        if (!result.interfaces.length) setNotice("Windows returned no adapters.");
      } else if (action === "start") {
        await api("/windows/monitor", json("PUT", {interface: adapter, flows}));
        setNames([]);
        setNotice("Waiting for the first measurement.");
      } else {
        await api("/windows/monitor", {method: "DELETE"});
        setNotice("Windows monitoring stopped.");
      }
    } catch (error) { setNotice(describe(error)); }
    finally { setBusy(false); }
  }
  return <div className="sensor-controls">
    {state.windows_interface ? <>
      <span>Monitoring <strong>{state.windows_interface}</strong></span>
      <button className="secondary" disabled={busy} onClick={() => void act("stop")}>Stop Windows monitor</button>
    </> : names.length ? <>
      <label>Windows adapter <select value={adapter} onChange={event => setAdapter(event.target.value)}><option value="">Choose an adapter</option>{names.map(name => <option key={name}>{name}</option>)}</select></label>
      {state.windows_flow_choice && <label><input type="checkbox" checked={flows} onChange={event => setFlows(event.target.checked)} /> Score host TCP/UDP flows (requires Windows Dumpcap and Npcap)</label>}
      <button disabled={!adapter || busy} onClick={() => void act("start")}>Start Windows monitor</button>
    </> : <button className="secondary" disabled={busy} onClick={() => void act("choose")}>Choose Windows adapter</button>}
    {notice && !(notice.startsWith("Waiting") && state.windows === "ready") && <span role="status">{notice}</span>}
  </div>;
}
