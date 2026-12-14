(() => {
  "use strict";

  const $ = id => document.getElementById(id);
  const template = id => $(id + "-template").content.firstElementChild.cloneNode(true);
  const storageKey = "daily-tracker.v1";
  const starters = ["Content Creation", "My Website", "Website redesign",
    "Cold Outreach", "Designing", "Resting", "Planning"];
  const pad = number => String(number).padStart(2, "0");
  const dateKey = date => [String(date.getFullYear()).padStart(4, "0"),
    pad(date.getMonth() + 1), pad(date.getDate())].join("-");
  // Use local noon for calendar arithmetic, including days with a DST change.
  const asDate = day => {
    const [year, month, date] = day.split("-").map(Number);
    return new Date(year, month - 1, date, 12);
  };
  const weekday = new Intl.DateTimeFormat("en-US", { weekday: "long" });
  const month = new Intl.DateTimeFormat("en-US", { month: "short" });
  const dayLabel = day => asDate(day).toLocaleDateString("en-US", {
    weekday: "long", month: "short", day: "numeric"
  });
  const longLabel = day => asDate(day).toLocaleDateString("en-US", { dateStyle: "full" });
  const isDay = day => /^[0-9]{4}-[0-9]{2}-[0-9]{2}$/.test(day) &&
    day >= "1000-01-01" && dateKey(asDate(day)) === day;

  function shift(day, offset) {
    const date = asDate(day);
    date.setDate(date.getDate() + offset);
    return dateKey(date);
  }

  function monday(day) {
    return shift(day, -((asDate(day).getDay() + 6) % 7));
  }

  function rangeLabel(first, showYear = true) {
    const start = asDate(first);
    const end = asDate(shift(first, 6));
    const same = start.getMonth() === end.getMonth();
    const startText = month.format(start) + " " + start.getDate();
    const endText = (same ? "" : month.format(end) + " ") + end.getDate();
    return startText + (same && showYear ? "–" : " – ") + endText +
      (showYear ? ", " + end.getFullYear() : "");
  }

  function parts(ms) {
    const s = Math.floor(ms / 1000);
    return [Math.floor(s / 3600), Math.floor(s / 60) % 60, s % 60];
  }

  function duration(ms, live = false) {
    const [h, m, s] = parts(ms);
    if (live) return (h ? h + ":" : "") + pad(m) + ":" + pad(s);
    if (h) return h + "h " + pad(m) + "m";
    if (m) return m + "m";
    return ms > 0 ? Math.max(1, s) + "s" : "0m";
  }

  function makeTasks(names) {
    return names.map(name => ({
      id: Array.from(crypto.getRandomValues(new Uint32Array(3)), n => n.toString(36)).join("-"),
      name, ms: 0, done: false
    }));
  }

  let suggestions;
  const newState = () => ({ version: 1, days: {}, running: null });
  let state = newState();
  let today = dateKey(new Date());
  let selected = today;
  let canSave = true;
  let edit = null;
  let planDay = null;
  let timeFields = [];
  let pendingAction;

  // Only use validated records from a backup or a different browser tab.
  function parseState(text) {
    const value = JSON.parse(text);
    const invalid = () => { throw new Error("Invalid tracker data"); };
    if (value?.version !== 1 || !value.days || typeof value.days !== "object" ||
        Array.isArray(value.days)) invalid();
    const result = newState();
    for (const [day, list] of Object.entries(value.days)) {
      if (!isDay(day) || !Array.isArray(list)) invalid();
      const ids = new Set();
      result.days[day] = list.map(({ id, name, ms, done }) => {
        if (typeof id !== "string" || !/^[a-z0-9-]{1,64}$/i.test(id) || ids.has(id) ||
            typeof name !== "string" || !name.trim() || name.length > 250 ||
            !Number.isSafeInteger(ms) || ms < 0 || ms > 3_600_000_000 ||
            typeof done !== "boolean") invalid();
        ids.add(id);
        return { id, name, ms, done };
      });
    }
    if (value.running !== null) {
      const { day, id, at, until } = value.running;
      if (!result.days[day]?.find(task => task.id === id && !task.done) ||
          !Number.isSafeInteger(at) || !Number.isSafeInteger(until) ||
          at <= 0 || until <= at || until - at > 26 * 3600_000) invalid();
      result.running = { day, id, at, until };
    }
    return result;
  }

  function storageProblem(reason) {
    canSave = false;
    $("storage-warning").hidden = false;
    $("storage-warning").textContent = reason + " Changes will only last in this tab. Export a backup before closing it.";
    $("storage-info").textContent = $("storage-warning").textContent;
  }

  function load() {
    try {
      const saved = localStorage.getItem(storageKey);
      state = saved === null ? newState() : parseState(saved);
    } catch {
      storageProblem("Couldn’t load local data. Any existing records are untouched.");
    }
  }

  function save() {
    if (!canSave) return;
    try {
      localStorage.setItem(storageKey, JSON.stringify(state));
    } catch {
      storageProblem("Your browser couldn’t save this change.");
    }
  }

  const hasStarters = day => day === today && !Object.keys(state.days).length;
  const tasksOn = day => hasStarters(day) ? suggestions : state.days[day] || [];
  const isRunning = (day, task) => state.running?.day === day && state.running.id === task.id;
  const currentTask = (data = state) => data.running &&
    data.days[data.running.day].find(task => task.id === data.running.id);

  function rememberList(day) {
    return state.days[day] ??= tasksOn(day);
  }

  function elapsed(task, timer, now) {
    return Math.min(3_600_000_000, task.ms + Math.max(0, Math.min(now, timer.until) - timer.at));
  }

  function stop(data = state, now = Date.now()) {
    if (!data.running) return;
    const task = currentTask(data);
    task.ms = elapsed(task, data.running, now);
    data.running = null;
  }

  function totalMs(list) {
    return list.reduce((sum, task) => sum + task.ms, 0);
  }

  function update(message, target) {
    save();
    render();
    if (message) $("status").textContent = message;
    if (target) $(target)?.focus({ preventScroll: true });
  }

  function toggleTimer(task) {
    const now = Date.now();
    if (selected !== dateKey(new Date(now))) {
      tick();
      return;
    }
    const pause = isRunning(selected, task);
    stop(state, now);
    if (!pause) {
      rememberList(selected);
      task.done = false;
      const end = new Date(now);
      end.setHours(24, 0, 0, 0);
      state.running = { day: selected, id: task.id, at: now, until: end.getTime() };
    }
    update((pause ? "Paused " : "Started ") + task.name, "play-" + task.id);
  }

  function resetTimer(day, task) {
    const action = isRunning(day, task) ? "stop the timer and clear" : "clear";
    const detail = "This will " + action + " all time logged for “" + task.name + "” on " + dayLabel(day) + ".";
    confirmAction("Reset timer?", detail, "Reset timer", () => {
      if (isRunning(day, task)) stop();
      task.ms = 0;
      const target = (day === today ? "play-" : "name-") + task.id;
      update("Timer reset for " + task.name, day === selected ? target : null);
    });
  }

  function toggleDone(task) {
    rememberList(selected);
    if (isRunning(selected, task)) stop();
    task.done = !task.done;
    update((task.done ? "Completed " : "Reopened ") + task.name, "check-" + task.id);
  }

  function choose(day, focus = false) {
    if (!isDay(day)) return;
    selected = day;
    render();
    if (focus) $("days").querySelector('[aria-pressed="true"]').focus({ preventScroll: true });
    $("status").textContent = longLabel(day);
  }

  function renderWeek() {
    const start = monday(selected);
    const label = rangeLabel(start);
    $("range").textContent = label;
    $("range").classList.toggle("long", label.length > 16);
    $("range").setAttribute("aria-label", "Go to date, " + label);
    $("today").hidden = selected === today;
    $("previous").disabled = !isDay(shift(selected, -7));
    $("next").disabled = !isDay(shift(selected, 7));
    $("days").replaceChildren();
    for (let i = 0; i < 7; i++) {
      const day = shift(start, i);
      const date = asDate(day);
      const button = document.createElement("button");
      button.className = "day";
      button.disabled = !isDay(day);
      button.setAttribute("aria-label", longLabel(day));
      button.setAttribute("aria-pressed", day === selected);
      if (day === today) button.setAttribute("aria-current", "date");
      const full = document.createElement("span");
      full.className = "long";
      full.textContent = weekday.format(date);
      const short = document.createElement("span");
      short.className = "short";
      short.textContent = full.textContent.slice(0, 3);
      const number = document.createElement("strong");
      number.textContent = date.getDate();
      button.append(full, short, number);
      button.onclick = () => choose(day, true);
      $("days").append(button);
    }
  }

  function renderTasks() {
    // A restored empty backup must never inherit edits made to an old starter list.
    if (hasStarters(selected)) suggestions = makeTasks(starters);
    const list = tasksOn(selected);
    const showStarters = hasStarters(selected);
    $("task-heading").textContent = "Tasks for " + longLabel(selected);
    $("list").replaceChildren();
    $("list").hidden = $("list-actions").hidden = $("total").hidden = !list.length;
    $("empty").hidden = !!list.length;
    timeFields = [];
    if (!list.length) {
      $("empty-date").textContent = dayLabel(selected);
      $("empty-title").textContent = selected < today ? "No tasks recorded" : "Plan your day";
      const previous = Object.keys(state.days).filter(day => day < selected && state.days[day].length).sort().pop();
      $("reuse").textContent = previous ? "Copy tasks from " + dayLabel(previous) : "Use starter tasks";
      $("reuse").onclick = () => openPlanner(false, previous ? state.days[previous].map(t => t.name) : starters);
      return;
    }
    $("fresh").hidden = !showStarters;
    $("progress").hidden = showStarters;
    $("progress").textContent = list.filter(t => t.done).length + " of " + list.length + " done";

    for (const task of list) {
      const row = template("task");
      const check = row.querySelector(".check");
      const name = row.querySelector(".task-name");
      const play = row.querySelector(".play");
      const reset = row.querySelector(".reset");
      const time = row.querySelector(".duration");
      const live = isRunning(selected, task);
      row.classList.toggle("running", live);
      row.classList.toggle("done", task.done);
      check.id = "check-" + task.id;
      check.setAttribute("aria-checked", task.done);
      check.setAttribute("aria-label", "Complete " + task.name);
      check.title = task.done ? "Mark incomplete" : "Mark complete";
      check.onclick = () => toggleDone(task);

      name.textContent = task.name;
      name.id = "name-" + task.id;
      name.title = "Edit task";
      name.setAttribute("aria-label", "Edit " + task.name);
      name.onclick = () => openEditor(task);
      play.id = "play-" + task.id;
      play.disabled = selected !== today;
      play.title = live ? "Pause timer" : task.done ? "Reopen and start timer" : "Start timer";
      play.setAttribute("aria-label", play.title + " for " + task.name);
      play.onclick = () => toggleTimer(task);
      reset.disabled = !live && task.ms === 0;
      reset.setAttribute("aria-label", "Reset timer for " + task.name);
      reset.onclick = () => resetTimer(selected, task);

      time.title = "Edit time spent";
      time.onclick = () => openEditor(task, true);
      timeFields.push({ task, field: time.firstElementChild });
      $("list").append(row);
    }
  }

  function entry(title, detail, total, action, active = false) {
    const button = template("entry");
    button.querySelector("strong").textContent = title;
    button.querySelector("small").textContent = detail;
    button.querySelector(".entry-total").textContent = total ? duration(total) : "—";
    button.onclick = action;
    button.classList.toggle("active", active);
    return button;
  }

  function dayEntry(day) {
    const list = state.days[day] || [];
    const active = list.filter(t => t.ms || t.done);
    const names = (active.length ? active : list).map(t => t.name);
    const detail = names.slice(0, 2).join(" · ") +
      (names.length > 2 ? " +" + (names.length - 2) : "");
    return entry(dayLabel(day), detail || "No tasks", totalMs(list), () => {
      if ($("summary").open) $("summary").close();
      choose(day, true);
      window.scrollTo({ top: 0 });
    }, day === selected);
  }

  function weekInfo(start) {
    const days = Array.from({ length: 7 }, (_, i) => shift(start, i));
    const lists = days.map(day => state.days[day] || []);
    const count = lists.filter(list => list.some(t => t.ms || t.done)).length;
    return {
      days,
      detail: count ? count + (count === 1 ? " day" : " days") + " with activity" : "No activity",
      total: lists.reduce((sum, list) => sum + totalMs(list), 0)
    };
  }

  function showSummary(start, info) {
    $("summary-title").textContent = rangeLabel(start);
    $("week-total").textContent = duration(info.total) + " in total · " + info.detail;
    $("week-days").replaceChildren(...info.days.map(dayEntry));
    $("summary").showModal();
  }

  // The viewport handles wheel, trackpad, keyboard and touch scrolling natively.
  // Keep the visible rail in sync even on systems that hide native scrollbars.
  const viewport = $("history-viewport");
  const track = $("history-track");
  const thumb = $("history-thumb");
  let scrollRatio = 0;
  let grabOffset = 0;

  function positionThumb() {
    const maxScroll = viewport.scrollHeight - viewport.clientHeight;
    const top = Math.max(0, Math.min(viewport.scrollTop, maxScroll));
    thumb.style.transform = "translateY(" + top * scrollRatio + "px)";
  }

  function measureHistory() {
    const { clientHeight, scrollHeight } = viewport;
    const overflow = scrollHeight - clientHeight;
    track.hidden = overflow <= 0;
    if (overflow <= 0) return;
    const height = Math.max(28, Math.round(clientHeight * clientHeight / scrollHeight));
    thumb.style.height = height + "px";
    scrollRatio = (clientHeight - height) / overflow;
    positionThumb();
  }

  function dragHistory(event) {
    if (!track.hasPointerCapture(event.pointerId) || !scrollRatio) return;
    const y = event.clientY - track.getBoundingClientRect().top - grabOffset;
    viewport.scrollTop = y / scrollRatio;
  }

  track.addEventListener("pointerdown", event => {
    if (event.button !== 0 || !event.isPrimary) return;
    event.preventDefault();
    const rect = thumb.getBoundingClientRect();
    const offset = event.clientY - rect.top;
    grabOffset = offset >= 0 && offset <= rect.height ? offset : rect.height / 2;
    track.setPointerCapture(event.pointerId);
    dragHistory(event);
  });
  track.addEventListener("pointermove", dragHistory);
  viewport.addEventListener("scroll", positionThumb, { passive: true });
  const historySize = new ResizeObserver(measureHistory);
  historySize.observe(viewport);
  historySize.observe($("history-entries"));

  function renderHistory() {
    // Prioritize dates with real records, including after a break between weeks.
    const previous = Object.keys(state.days)
      .filter(day => day < today && state.days[day].length).sort().reverse();
    const latest = previous.slice(0, 3);
    for (let i = 1; latest.length < 3; i++) {
      const day = shift(today, -i);
      if (!latest.includes(day)) latest.push(day);
    }
    $("past-days").replaceChildren(...latest.sort().reverse().map(dayEntry));

    const start = monday(today);
    const weeks = new Set(previous.map(monday).filter(day => day < start));
    for (let i = 1; weeks.size < 2; i++) weeks.add(shift(start, -7 * i));
    const rows = Array.from(weeks).sort().reverse().map(day => {
      const info = weekInfo(day);
      const otherYear = day.slice(0, 4) !== today.slice(0, 4);
      return entry(rangeLabel(day, otherYear), info.detail, info.total, () => showSummary(day, info));
    });
    $("past-weeks").replaceChildren(...rows);
  }

  function render() {
    renderWeek();
    renderTasks();
    renderHistory();
    const running = currentTask();
    $("pause").hidden = !running;
    $("active-name").textContent = running?.name || "";
    $("pause").title = running ? "Pause " + running.name : "";
    $("pause").setAttribute("aria-label", $("pause").title);
    drawTime(Date.now());
  }

  // Center each bar in its six-degree sector, starting at twelve o’clock.
  const ring = $("seconds-ring");
  for (let i = 0; i < 60; i++) {
    const bar = document.createElementNS(ring.namespaceURI, "path");
    bar.setAttribute("d", "M186 8v42");
    bar.setAttribute("transform", "rotate(" + (i * 6 + 3) + " 186 186)");
    ring.append(bar);
  }

  function drawTime(now) {
    const date = new Date(now);
    const hour = pad(date.getHours());
    const minute = pad(date.getMinutes());
    const timestamp = hour + ":" + minute + ":" + pad(date.getSeconds());
    const display = $("clock");
    if (display.dateTime !== timestamp) {
      if (display.dateTime.slice(0, 5) !== timestamp.slice(0, 5)) {
        $("clock-hour").textContent = hour;
        $("clock-minute").textContent = minute;
      }
      display.dateTime = timestamp;
      display.setAttribute("aria-label", timestamp);
      ring.querySelector(".current")?.classList.remove("current");
      const current = ring.children[date.getSeconds()];
      current.style.animationDelay = "-" + date.getMilliseconds() + "ms";
      current.classList.add("current");
    }
    let total = 0;
    for (const { task, field } of timeFields) {
      const live = isRunning(selected, task);
      const ms = live ? elapsed(task, state.running, now) : task.ms;
      total += ms;
      const text = duration(ms, live);
      if (field.textContent !== text) {
        field.textContent = text;
        field.parentElement.setAttribute("aria-label", "Edit time for " + task.name + ", " + text);
      }
    }
    if (timeFields.length) {
      const text = "Total · " + duration(total);
      if ($("total").textContent !== text) $("total").textContent = text;
    }
    if ($("editor").open && edit && isRunning(edit.day, edit.task)) {
      fillTime(elapsed(edit.task, state.running, now));
    }
  }

  function tick() {
    const now = Date.now();
    const day = dateKey(new Date(now));
    const rollover = today !== day;
    const expired = state.running && (state.running.until <= now || state.running.day !== day);
    if (expired) {
      stop(state, now);
      save();
      if ($("editor").open) refreshEditorTime();
    }
    if (rollover && selected === today) selected = day;
    today = day;
    if (expired || rollover) render();
    else drawTime(now);
  }

  function formError(dialogId, message = "") {
    const error = $(dialogId).querySelector(".error");
    error.hidden = !message;
    error.textContent = message;
  }

  $("names").oninput = () => formError("planner");
  $("name").oninput = () => formError("editor");

  function openPlanner(fresh = false, initial = []) {
    planDay = selected;
    $("plan-date").textContent = longLabel(planDay);
    $("planner-title").textContent = fresh || !tasksOn(planDay).length ? "Plan your day" : "Add tasks";
    $("names").value = initial.join("\n");
    $("keep-option").hidden = !hasStarters(planDay);
    $("keep").checked = !fresh;
    $("submit-plan").textContent = fresh || !tasksOn(planDay).length ? "Save tasks" : "Add tasks";
    formError("planner");
    $("planner").showModal();
  }

  $("plan-form").onsubmit = event => {
    event.preventDefault();
    const names = $("names").value.split(/\r?\n/).map(line => line.trim()).filter(Boolean);
    if (!names.length) return formError("planner", "Enter at least one task.");
    if (names.some(name => name.length > 250)) {
      return formError("planner", "Keep each task to 250 characters or fewer.");
    }
    const existing = state.days[planDay] ||
      (!$("keep-option").hidden && $("keep").checked ? suggestions : []);
    const added = makeTasks(names);
    state.days[planDay] = existing.concat(added);
    selected = planDay;
    $("planner").close();
    update(added.length + (added.length === 1 ? " task added" : " tasks added"), "name-" + added[0].id);
    $("name-" + added[0].id).scrollIntoView({ block: "nearest" });
  };

  const timeIds = ["hours", "minutes", "seconds"];
  function fillTime(ms) {
    parts(ms).forEach((value, i) => { $(timeIds[i]).value = value; });
  }

  function refreshEditorTime() {
    if (!edit) return;
    const live = isRunning(edit.day, edit.task);
    $("elapsed").disabled = live;
    $("pause-edit").hidden = !live;
    fillTime(live ? elapsed(edit.task, state.running, Date.now()) : edit.task.ms);
  }

  function openEditor(task, timeOnly = false) {
    edit = { day: selected, task };
    $("edit-date").textContent = longLabel(edit.day);
    $("name").value = task.name;
    formError("editor");
    refreshEditorTime();
    $("editor").showModal();
    if (timeOnly) {
      if ($("elapsed").disabled) $("pause-edit").focus();
      else {
        $("minutes").focus();
        $("minutes").select();
      }
    } else $("name").select();
  }

  $("pause-edit").onclick = () => {
    if (edit && isRunning(edit.day, edit.task)) {
      stop();
      update("Timer paused");
      refreshEditorTime();
      $("minutes").focus();
    }
  };

  $("edit-form").onsubmit = event => {
    event.preventDefault();
    const name = $("name").value.trim();
    if (!name) return formError("editor", "Enter a task name.");
    const { task, day } = edit;
    const list = rememberList(day);
    if (!list.includes(task)) return formError("editor", "This list changed. Reopen the task to edit it.");
    task.name = name;
    if (!isRunning(day, task)) {
      const [h, m, s] = timeIds.map(id => $(id).valueAsNumber);
      const seconds = (h * 60 + m) * 60 + s;
      if (seconds !== Math.floor(task.ms / 1000)) task.ms = seconds * 1000;
    }
    $("editor").close();
    selected = day;
    update("Saved " + name, "name-" + task.id);
  };

  function confirmAction(title, detail, label, action) {
    $("confirm-title").textContent = title;
    $("confirm-detail").textContent = detail;
    $("confirm-action").textContent = label;
    pendingAction = action;
    $("confirm").showModal();
  }

  $("confirm-action").onclick = () => {
    $("confirm").close();
    pendingAction();
    pendingAction = null;
  };
  $("remove").onclick = () => {
    const { day, task } = edit;
    confirmAction("Delete task?", "This removes “" + task.name + "” and its time from " + dayLabel(day) + ".", "Delete", () => {
      if (isRunning(day, task)) stop();
      state.days[day] = tasksOn(day).filter(t => t.id !== task.id);
      $("editor").close();
      update("Task deleted", state.days[selected]?.length ? "add" : "plan");
    });
  };

  $("backups").onclick = () => {
    formError("data");
    $("data").showModal();
  };

  $("export").onclick = () => {
    const snapshot = JSON.parse(JSON.stringify(state));
    stop(snapshot); // Export a point-in-time total without interrupting the live task.
    const file = new Blob([JSON.stringify(snapshot, null, 2)], { type: "application/json" });
    const link = document.createElement("a");
    link.download = "Daily-Tracker-" + today + ".json";
    link.href = URL.createObjectURL(file);
    document.body.append(link);
    link.click();
    link.remove();
    setTimeout(() => URL.revokeObjectURL(link.href), 10000);
  };

  $("import").onclick = () => $("backup-file").click();
  $("backup-file").onchange = async event => {
    const file = event.target.files[0];
    if (!file) return;
    event.target.value = "";
    formError("data");
    try {
      const backup = parseState(await file.text());
      if (!$("data").open) return;
      stop(backup);
      const count = Object.values(backup.days).reduce((n, tasks) => n + tasks.length, 0);
      const detail = "This backup contains " + count + (count === 1 ? " task. " : " tasks. ") +
        "Importing it replaces all current tasks and times, including any active timer.";
      confirmAction("Replace local data?", detail, "Import", () => {
        state = backup;
        selected = today;
        $("data").close();
        update("Imported backup");
      });
    } catch {
      formError("data", "Choose a valid Daily Tracker JSON backup. No data was changed.");
    }
  };

  for (const dialog of document.querySelectorAll("dialog")) {
    dialog.querySelectorAll(".cancel, .close").forEach(button => {
      button.onclick = () => dialog.close();
    });
    dialog.addEventListener("click", event => {
      if (event.target !== dialog) return;
      const rect = dialog.getBoundingClientRect();
      if (event.clientX < rect.left || event.clientX > rect.right ||
          event.clientY < rect.top || event.clientY > rect.bottom) dialog.close();
    });
  }

  $("plan").onclick = $("add").onclick = () => openPlanner();
  $("fresh").onclick = () => openPlanner(true);
  $("previous").onclick = () => choose(shift(selected, -7));
  $("next").onclick = () => choose(shift(selected, 7));
  $("today").onclick = () => choose(today, true);
  $("range").onclick = () => {
    $("date").value = selected;
    $("jump").showModal();
  };
  $("jump-form").onsubmit = event => {
    event.preventDefault();
    $("jump").close();
    choose($("date").value, true);
  };
  $("go-today").onclick = () => {
    $("jump").close();
    choose(today, true);
  };
  $("pause").onclick = () => {
    stop();
    update("Timer paused");
  };

  document.addEventListener("keydown", event => {
    if (event.ctrlKey || event.altKey || event.metaKey || event.isComposing) return;
    if ($("planner").open && event.key === "Enter" && event.shiftKey) {
      event.preventDefault();
      $("plan-form").requestSubmit();
    } else if (!document.querySelector("dialog[open]")) {
      if (event.key.toLowerCase() === "n") {
        event.preventDefault();
        openPlanner();
      } else if (event.target.closest(".day") && ["ArrowLeft", "ArrowRight"].includes(event.key)) {
        event.preventDefault();
        choose(shift(selected, event.key === "ArrowLeft" ? -1 : 1), true);
      }
    }
  });

  window.addEventListener("storage", event => {
    if (!canSave || (event.key && event.key !== storageKey)) return;
    if ($("editor").open || $("summary").open || $("confirm").open) {
      $("confirm").close();
      $("editor").close();
      $("summary").close();
      $("status").textContent = "Updated from another tab.";
    }
    load();
    tick();
    render();
  });
  let nextTick;
  function syncClock() {
    clearTimeout(nextTick);
    tick();
    // Align updates to local second boundaries, including after sleep or tab throttling.
    nextTick = setTimeout(syncClock, 1000 - Date.now() % 1000);
  }
  document.addEventListener("visibilitychange", () => { if (!document.hidden) syncClock(); });
  window.addEventListener("pageshow", syncClock);
  load();
  syncClock();
  render();
})();
