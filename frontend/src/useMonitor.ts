import { useEffect, useRef, useState } from "react";
import { api, ApiError, type Mode, type RuntimeState, type Snapshot, type TimelineItem } from "./api";

function mergeEvents(
  current: TimelineItem[], incoming: TimelineItem[], oldestCursor: string, limit: number
) {
  const oldest = BigInt(oldestCursor);
  const byCursor = new Map(current.map(item => [item.cursor, item]));
  for (const item of incoming) byCursor.set(item.cursor, item);
  return [...byCursor.values()].filter(item => BigInt(item.cursor) >= oldest)
    .sort((a, b) => BigInt(a.cursor) > BigInt(b.cursor) ? -1 : 1).slice(0, limit);
}

export function useMonitor(mode: Mode, paired: boolean, onUnpaired: () => void) {
  const [timeline, setTimeline] = useState<TimelineItem[]>([]);
  const [alertHistory, setAlertHistory] = useState<TimelineItem[]>([]);
  const [state, setState] = useState<RuntimeState | null>(null);
  const [streamSite, setStreamSite] = useState<RuntimeState["browser"]>();
  const siteRevision = useRef(0);
  const [connection, setConnection] = useState("Connecting");
  const [now, setNow] = useState(Date.now());

  useEffect(() => {
    if (!paired) {
      setState(null);
      return;
    }
    let active = true;
    let timer = 0;
    const control = new AbortController();

    async function refresh() {
      try {
        const before = siteRevision.current;
        const result = await api<RuntimeState>("/state", { signal: control.signal });
        if (active) {
          setState(result);
          // A slower state response must not replace a newer tab change or stop message.
          if (siteRevision.current === before) setStreamSite(undefined);
        }
      } catch (error) {
        if (active && error instanceof ApiError && error.status === 401) onUnpaired();
        if (active) setState(null);
      } finally {
        if (active) {
          setNow(Date.now());
          timer = window.setTimeout(refresh, 1500);
        }
      }
    }

    void refresh();
    return () => {
      active = false;
      window.clearTimeout(timer);
      control.abort();
    };
  }, [paired, onUnpaired]);

  useEffect(() => {
    setStreamSite(undefined);
    if (!paired) {
      setTimeline([]);
      setAlertHistory([]);
      return;
    }
    let active = true;
    let socket: WebSocket | undefined;
    let retryTimer = 0;
    let cursor: string | undefined;
    let retryMs = 400;
    const control = new AbortController();
    setTimeline([]);
    setAlertHistory([]);
    setConnection("Connecting");

    function retry() {
      if (!active) return;
      setConnection("Disconnected");
      retryTimer = window.setTimeout(connect, retryMs);
      retryMs = Math.min(retryMs * 2, 5000);
    }

    async function connect() {
      if (!active) return;
      try {
        if (cursor === undefined) {
          const initial = await api<Snapshot>("/events?mode=" + mode + "&limit=100", {
            signal: control.signal
          });
          const recentAlerts = await api<Snapshot>("/alerts?mode=" + mode + "&limit=100", {
            signal: control.signal
          });
          if (!active) return;
          setTimeline(initial.events);
          setAlertHistory(recentAlerts.events);
          // Resume at the first snapshot so events committed during the alert fetch are replayed.
          cursor = initial.cursor;
        }
        const address = new URL("/api/v1/stream", location.href);
        address.protocol = location.protocol === "https:" ? "wss:" : "ws:";
        address.search = new URLSearchParams({ mode, cursor }).toString();
        if (mode === "live") address.searchParams.set("watch_site", "true");
        socket = new WebSocket(address);
        socket.onopen = () => {
          if (!active) return;
          retryMs = 400;
          setConnection("Connected");
        };
        socket.onmessage = ({ data }) => {
          if (!active) return;
          const message = JSON.parse(data) as ({ type: "events" | "reset" } & Snapshot)
            | {type: "browser"; browser: RuntimeState["browser"]};
          if (message.type === "browser") {
            if (mode === "live") {
              siteRevision.current++;
              setStreamSite(message.browser);
            }
            return;
          }
          if (message.type === "reset") {
            cursor = undefined;
          } else {
            cursor = message.cursor;
            setTimeline(items => mergeEvents(items, message.events, message.oldest_cursor, 150));
            const alerts = message.events.filter(item => item.event.payload.kind === "alert");
            setAlertHistory(items => mergeEvents(items, alerts, message.oldest_cursor, 100));
          }
        };
        socket.onclose = retry;
      } catch (error) {
        if (!active) return;
        if (error instanceof ApiError && error.status === 401) onUnpaired();
        else retry();
      }
    }

    void connect();
    return () => {
      active = false;
      control.abort();
      window.clearTimeout(retryTimer);
      socket?.close();
    };
  }, [mode, paired, onUnpaired]);

  return {
    timeline: timeline.filter(item => item.event.mode === mode),
    alertHistory: alertHistory.filter(item => item.event.mode === mode),
    state: state && streamSite && mode === "live" ? {...state, browser: streamSite} : state,
    now, connection
  };
}
