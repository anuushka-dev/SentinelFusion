import { useEffect, useRef, useState } from "react";
import { api, ApiError, describe, type Count } from "./api";

export function Camera({ available, disabled, latest, stale }: {
  available: boolean;
  disabled: boolean;
  latest: Count | undefined;
  stale: boolean;
}) {
  const video = useRef<HTMLVideoElement>(null);
  const media = useRef<MediaStream | null>(null);
  const current = useRef<AbortController | null>(null);
  const [session, setSession] = useState<string | null>(null);
  const [starting, setStarting] = useState(false);
  const [notice, setNotice] = useState("");

  function stop() {
    current.current?.abort();
    current.current = null;
    media.current?.getTracks().forEach(track => track.stop());
    media.current = null;
    if (video.current) video.current.srcObject = null;
    setSession(null);
    setStarting(false);
    void api("/vision/session", { method: "DELETE" }).catch(() => undefined);
  }

  useEffect(() => () => {
    const opened = current.current !== null;
    current.current?.abort();
    media.current?.getTracks().forEach(track => track.stop());
    if (opened) void api("/vision/session", { method: "DELETE" }).catch(() => undefined);
  }, []);

  async function start() {
    if (current.current) return;
    const control = new AbortController();
    current.current = control;
    setStarting(true);
    setNotice("");
    try {
      if (!navigator.mediaDevices?.getUserMedia) throw new Error("Camera permission is unavailable in this browser context.");
      const capture = await navigator.mediaDevices.getUserMedia({
        video: { width: { ideal: 640 }, height: { ideal: 480 } }, audio: false
      });
      if (control.signal.aborted) {
        capture.getTracks().forEach(track => track.stop());
        return;
      }
      media.current = capture;
      const result = await api<{ session_id: string }>("/vision/session", { method: "POST", signal: control.signal });
      if (control.signal.aborted) return;
      setSession(result.session_id);
      if (!video.current) throw new Error("The local preview is unavailable.");
      video.current.srcObject = capture;
      await video.current.play();
      capture.getVideoTracks().forEach(track => track.addEventListener("ended", stop, { once: true }));
      const canvas = document.createElement("canvas");
      const drawing = canvas.getContext("2d");
      if (!drawing) throw new Error("The browser could not prepare local camera frames.");
      while (!control.signal.aborted) {
        const element = video.current;
        if (element && element.videoWidth > 0) {
          const scale = Math.min(1, 480 / Math.max(element.videoWidth, element.videoHeight));
          canvas.width = Math.round(element.videoWidth * scale);
          canvas.height = Math.round(element.videoHeight * scale);
          drawing.drawImage(element, 0, 0, canvas.width, canvas.height);
          const blob = await new Promise<Blob | null>(resolve => canvas.toBlob(resolve, "image/jpeg", 0.75));
          if (blob && !control.signal.aborted) {
            try {
              await api("/vision/frame", {
                method: "POST", body: blob, signal: control.signal,
                headers: { "Content-Type": "image/jpeg", "X-Camera-Session": result.session_id }
              });
            } catch (error) {
              if (!(error instanceof ApiError) || error.status !== 429) throw error;
            }
          }
        }
        await new Promise(resolve => setTimeout(resolve, 450));
      }
    } catch (error) {
      if (!control.signal.aborted) {
        setNotice(error instanceof DOMException && error.name === "NotAllowedError"
          ? "Camera permission was denied." : describe(error));
        stop();
      }
    } finally {
      if (current.current === control) setStarting(false);
    }
  }

  const count = session && !stale && latest?.camera_session_id === session ? latest.count : null;
  const latency = count !== null ? latest?.inference_ms : null;
  return <section className="panel camera-panel" aria-labelledby="camera-heading">
    <div className="section-header">
      <div><h2 id="camera-heading">Person detection</h2><p>Local browser camera</p></div>
      <span className={"badge " + (session ? "on" : "")}>{session ? "Camera on" : available ? "Camera off" : disabled ? "Disabled" : "Unavailable"}</span>
    </div>
    <div className="preview">
      <video aria-label="Local camera preview" ref={video} autoPlay muted playsInline hidden={!session} />
      {!session && <div className="preview-empty"><span className="camera-icon" aria-hidden="true" />{available ? "Start the camera to show a preview" : disabled ? "Start the vision runtime in Ubuntu to enable the camera" : "Person detector is unavailable"}</div>}
      {session && <span className="rec-indicator"><i /> LIVE PREVIEW</span>}
    </div>
    {notice && <p className="inline-error" role="status">{notice}</p>}
    <div className="camera-footer">
      <div><span className="muted">People</span><strong>{count === null ? "—" : count}</strong></div>
      <div><span className="muted">Inference</span><strong>{latency == null ? "—" : Math.round(latency) + " ms"}</strong></div>
      {session || starting
        ? <button type="button" className="secondary" onClick={stop}>Stop camera</button>
        : <button type="button" disabled={!available} onClick={() => void start()}>Start camera</button>}
    </div>
  </section>;
}
