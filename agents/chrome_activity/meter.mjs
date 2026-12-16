// Runs in the extension's isolated world on one explicitly selected top document.
// The observer retains three numbers. No names, paths or timing entries are kept.
export function readPageTotals(expectedHost, start) {
  if (window !== window.top || !["http:", "https:"].includes(location.protocol) ||
      location.hostname.toLowerCase().replace(/\.$/, "") !== expectedHost) return null;
  if (document.visibilityState !== "visible") return {hidden: true};
  if (start) globalThis.__sfPageMeter?.stop();
  // A stale lease or a page restored from the back-forward cache needs a new click.
  if (!start && !globalThis.__sfPageMeter) return null;

  if (!globalThis.__sfPageMeter) {
    const totals = {transfer_bytes: 0, measured: 0, resources: 0};
    let observing = false;
    let lease;
    let lastRead = Date.now();
    let expired;
    const observer = new PerformanceObserver(list => add(list.getEntries()));
    function add(entries) {
      for (const entry of entries) {
        if (totals.resources >= 1_000_000 ||
            !Number.isSafeInteger(totals.transfer_bytes + entry.transferSize)) {
          stop();
          return;
        }
        totals.resources++;
        if (entry.transferSize > 0) {
          totals.transfer_bytes += entry.transferSize;
          totals.measured++;
        }
      }
    }
    function pause() {
      observer.disconnect();
      observing = false;
      clearTimeout(lease);
    }
    function stop() {
      pause();
      clearTimeout(expired);
      window.removeEventListener("blur", pause);
      window.removeEventListener("pagehide", stop);
      document.removeEventListener("visibilitychange", pause);
      delete globalThis.__sfPageMeter;
    }
    function read() {
      // Frozen tabs can defer timers, so check elapsed time before resuming.
      const now = Date.now();
      if (now < lastRead || now - lastRead >= 90000) {
        stop();
        return null;
      }
      lastRead = now;
      if (!observing) {
        observer.observe({type: "resource"});
        observing = true;
      }
      // An extension reload or a suspended worker must not leave a running observer.
      clearTimeout(lease);
      clearTimeout(expired);
      lease = setTimeout(pause, 10000);
      expired = setTimeout(stop, 90000);
      add(observer.takeRecords());
      return globalThis.__sfPageMeter ? totals : null;
    }
    globalThis.__sfPageMeter = {read, stop};
    window.addEventListener("blur", pause);
    window.addEventListener("pagehide", stop);
    document.addEventListener("visibilitychange", pause);
    // Take a single initial snapshot. Subsequent entries arrive directly, even if
    // the page clears or fills its resource timing buffer.
    add(performance.getEntriesByType("navigation"));
    add(performance.getEntriesByType("resource"));
  }
  return globalThis.__sfPageMeter?.read() ?? null;
}

