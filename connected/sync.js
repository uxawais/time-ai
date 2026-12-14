  // The SQLite revision is shared by the UI, other tabs and Codex.
  let revision = -1;
  let writing = false;
  let queued = null;
  let polling = false;
  let changes = 0;

  async function request(path, body) {
    const options = { cache: "no-store", headers: { "X-Tracker": "1" } };
    if (body) {
      options.method = "POST";
      options.headers["Content-Type"] = "application/json";
      options.body = JSON.stringify(body);
      options.keepalive = options.body.length < 16000;
    }
    const response = await fetch(path, options);
    if (response.status === 409) throw new Error("The database changed in another window or connected tool. Your edit did not overwrite it.");
    if (!response.ok) throw new Error("The tracker database did not accept the request.");
    return response.status === 204 ? null : response.json();
  }

  function save() {
    if (!canSave) return;
    changes++;
    queued = structuredClone(state);
    flush();
  }

  async function flush() {
    if (writing) return;
    writing = true;
    try {
      while (queued) {
        const snapshot = queued;
        queued = null;
        const result = await request("/state", {revision, state: snapshot});
        revision = result.revision;
      }
    } catch (error) {
      storageProblem(error.message + " Export your edits, then reopen the tracker to see saved data.");
    } finally {
      writing = false;
    }
  }

  async function refresh() {
    if (!canSave || polling || writing || document.querySelector("dialog[open]")) return;
    const start = changes;
    polling = true;
    try {
      const incoming = await request("/state?since=" + revision);
      if (changes !== start || document.querySelector("dialog[open]")) return;
      if (incoming) {
        state = parseState(JSON.stringify(incoming.state));
        revision = incoming.revision;
        tick();
        render();
      }
      if (canSave) $("storage-warning").hidden = true;
    } catch {
      $("storage-warning").textContent = "Waiting for the tracker service. Reopen Daily Tracker before making edits.";
      $("storage-warning").hidden = false;
    } finally {
      polling = false;
    }
  }

  window.addEventListener("beforeunload", event => {
    if (writing || !canSave) {
      event.preventDefault();
      event.returnValue = true;
    }
  });

  async function loadDatabase() {
    try {
      const data = await request("/state");
      state = parseState(JSON.stringify(data.state));
      revision = data.revision;
    } catch {
      document.querySelector(".workspace").hidden = true;
      document.querySelector(".week").hidden = true;
      $("storage-warning").textContent = "Could not open the tracker database. Restart Daily Tracker and reload this page.";
      $("storage-warning").hidden = false;
      return;
    }
    syncClock();
    render();
    setInterval(refresh, 1250);
    setInterval(() => request("/health").catch(() => {}), 30000);
    window.addEventListener("focus", refresh);
    document.addEventListener("visibilitychange", () => { if (!document.hidden) refresh(); });
  }
