// All Google traffic and credentials stay outside the tracker page.
  let driveBusy = false;
  let restoring = false;
  const localStamp = value => new Date(value).toLocaleString();
  const weekStart = monday(today);
  for (let day = 0; day < 7; day++) {
    $("drive-day").add(new Option(weekday.format(asDate(shift(weekStart, day))), String(day)));
  }

  function driveMessage(text = "", error = false) {
    const el = $("drive-message");
    el.hidden = !text;
    el.textContent = text;
    el.classList.toggle("danger", error);
    if (text && settings.open) el.scrollIntoView({block:"nearest"});
  }

  function showDrive(data, action) {
    $("drive").hidden = false;
    $("drive-connect").hidden = !data.available || data.connected;
    $("drive-disconnect").hidden = !data.connected && !data.weekly && data.error !== "cleanup";
    $("drive-tools").hidden = !data.connected;
    $("drive-status").textContent = !data.available ? "Disabled in this build" :
      data.connected ? "Connected" : "Not connected";
    if (action !== "preview") $("drive-list").replaceChildren();
    if (!data.connected) $("drive-last").textContent = "";
    if (!data.connected) return;
    $("drive-last").textContent = data.last ? "Last backup · " + localStamp(data.last) : "No backup yet";
    if (!action || ["connect", "schedule", "disable"].includes(action)) {
      $("drive-day").value = data.weekly?.day ?? "";
      $("drive-time").value = data.weekly?.clock ?? "";
    }
    $("drive-disable").hidden = !data.weekly;
    if (data.items) {
      const list = $("drive-list");
      for (const item of data.items) {
        const row = document.createElement("div");
        row.className = "integration-row";
        const stamp = document.createElement("small");
        stamp.textContent = localStamp(item.created);
        row.append(stamp, integrationButton("Restore", "plain", () => driveAction("preview", {id:item.id})));
        list.append(row);
      }
      if (list.firstChild) list.firstChild.scrollIntoView({block:"nearest"});
      else driveMessage("No previous backups.");
    }
  }

  async function driveRequest(action, fields) {
    const headers = {"X-Tracker":"1"};
    const options = {headers, cache:"no-store"};
    if (action) {
      headers["Content-Type"] = "application/json";
      options.method = "POST";
      options.body = JSON.stringify({action, ...fields});
    }
    const result = await fetch("/drive", options);
    if (!result.ok) throw result.status;
    return result.json();
  }

  async function driveAction(action, fields = {}) {
    if (driveBusy) return;
    driveBusy = true;
    restoring = action === "restore";
    const controls = () => $("drive").querySelectorAll("button, select, input");
    controls().forEach(el => el.disabled = true);
    driveMessage({connect:"Continue in your browser…", backup:"Backing up…", history:"Loading backups…",
      preview:"Checking backup…", restore:"Restoring backup…"}[action]);
    try {
      if (["backup", "preview", "restore"].includes(action)) {
        while (writing) await new Promise(resolve => setTimeout(resolve, 25));
        if (!canSave || queued || revision < 0) throw 409;
        if (action === "preview") fields.revision = revision;
      }
      const data = await driveRequest(action, fields);
      driveMessage();
      showDrive(data, action);
      if (data.ticket && settings.open) {
        const detail = "This backup contains " + data.count + (data.count === 1 ? " task. " : " tasks. ") +
          "Restoring it replaces all current tasks and times, including any active timer.";
        confirmAction("Replace local data?", detail, "Restore", () => driveAction("restore", {ticket:data.ticket}));
      } else if (data.restored) {
        state = parseState(JSON.stringify(data.restored.state));
        revision = data.restored.revision;
        selected = today;
        settings.close();
        render();
        $("status").textContent = "Backup restored";
      } else if (data.revoked === false) {
        driveMessage("Disconnected locally. Remove access in your Google Account to finish.", true);
      } else if (action === "schedule") driveMessage("Weekly backup scheduled.");
      else if (action === "disable") driveMessage("Weekly backup disabled.");
      else if (action === "backup") driveMessage("Backup saved.");
      else if (data.error) driveMessage({
        expired:"Reconnect Google Drive to resume backups.",
        failed:"The last backup failed. Try again when online.",
        cleanup:"Windows could not remove the scheduled task."
      }[data.error], true);
    } catch (code) {
      if (action) {
        try { showDrive(await driveRequest()); } catch {}
      }
      driveMessage({
        401:"Reconnect Google Drive to resume backups.",
        409:"The tracker changed. Reopen Settings and try again.",
        423:"Another Google Drive operation is in progress."
      }[code] || (action === "schedule" || action === "disable" ?
        "Couldn’t update the weekly backup schedule." : "Couldn’t complete the Google Drive request. Try again."), true);
    } finally {
      controls().forEach(el => el.disabled = false);
      driveBusy = restoring = false;
    }
  }

  settings.addEventListener("cancel", event => { if (restoring) event.preventDefault(); });
  settings.addEventListener("click", event => {
    if (restoring && (event.target === settings || event.target.closest(".close"))) event.stopImmediatePropagation();
  }, true);
  $("drive-connect").onclick = () => driveAction("connect");
  $("drive-backup").onclick = () => driveAction("backup");
  $("drive-history").onclick = () => driveAction("history");
  $("drive-weekly").onsubmit = event => {
    event.preventDefault();
    driveAction("schedule", {day:Number($("drive-day").value), clock:$("drive-time").value});
  };
  $("drive-disable").onclick = () => driveAction("disable");
  $("drive-disconnect").onclick = () => confirmAction("Disconnect Google Drive?",
    "Weekly backups will stop. Your local data will stay on this computer.", "Disconnect",
    () => driveAction("disconnect"));
