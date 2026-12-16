import { useEffect, useState } from "react";
import { api, describe } from "./api";

type Phone = {topic: string; enabled: boolean; sending: boolean; result: string; at: string | null};
export function AlertControls() {
  const [phone, setPhone] = useState<Phone | null>(null);
  const [error, setError] = useState("");
  const [example, setExample] = useState("");
  const [busy, setBusy] = useState(false);
  useEffect(() => {
    const control = new AbortController();
    let timer = 0;
    async function poll() {
      try {
        const result = await api<Phone>("/phone", {signal: control.signal});
        if (!control.signal.aborted) setPhone(result);
      } catch (e) { if (!control.signal.aborted) setError(describe(e)); }
      finally { if (!control.signal.aborted) timer = window.setTimeout(poll, 3500); }
    }
    void poll();
    return () => { control.abort(); clearTimeout(timer); };
  }, []);
  async function act(action: string) {
    setBusy(true); setError("");
    try {
      if (action === "simulate") {
        const result = await api<{payload: {explanation: string}}>("/alerts/simulate", {method:"POST"});
        setExample(result.payload.explanation);
      } else setPhone(await api<Phone>("/phone/" + action, {method:"POST"}));
    } catch(e) { setError(describe(e)); } finally { setBusy(false); }
  }
  return <section className="panel event-panel" aria-label="Alert tools">
    <div className="section-header"><h2>Alert tools</h2></div>
    <div className="signal-body alert-tools">
      <div><h3>Simulate a security alert</h3><p>Run the service rule against a made-up TCP connection on port 23. The simulation stays local and uses its own event history.</p>
        <button type="button" className="secondary" disabled={busy} onClick={() => void act("simulate")}>Run alert simulation</button>
        {example && <p className="review" role="status"><strong>Simulation · review suggested</strong><br/>{example}</p>}</div>
      <div><h3>Phone notifications</h3><p>Use the ntfy app on Android or iPhone. Enabling delivery sends a generic notification through ntfy.sh for new live alerts. Network addresses, websites and device names stay here.</p>
        {!phone?.topic ? <button type="button" className="secondary" disabled={!phone || busy} onClick={() => void act("prepare")}>Create phone topic</button> : <>
          <label>Subscribe to this topic in ntfy <input readOnly value={phone.topic} onFocus={e => e.target.select()} /></label>
          <p>Keep the topic private. Anyone who knows it can read or publish messages there.</p>
          <div className="signal-actions">{phone.enabled
            ? <button type="button" disabled={busy || phone.sending} onClick={() => void act("test")}>Send test to phone</button>
            : <button type="button" disabled={busy} onClick={() => void act("enable")}>Enable phone alerts</button>}
            <button type="button" className="secondary" disabled={busy} onClick={() => void act("disable")}>Disconnect phone</button></div>
        </>}
        <p role="status">{phone?.enabled ? (phone.sending ? "Sending…" : phone.result + (phone.at ? " · " + new Date(phone.at).toLocaleTimeString() : "")) : "Phone delivery is off"}</p></div>
      {error && <p className="inline-error" role="alert">{error}</p>}
    </div>
  </section>;
}
