  // Only the Windows launcher enables client configuration.
  const settings = $("integrations");
  const clientNames = { codex: "Codex", claude: "Claude Desktop" };
  const clientStatus = {
    available: "Not configured",
    configured: "Configured",
    manual: "Configured manually. Remove daily_tracker in the client to disconnect.",
    missing: "No settings found. Open the app first, then reopen Settings.",
    conflict: "A different or disabled daily_tracker entry exists. Check the client’s settings.",
    invalid: "Couldn’t read the client’s settings. Check its configuration file."
  };
  let busy = false;

  function integrationMessage(text = "", error = false) {
    const element = $("integration-status");
    element.hidden = !text;
    element.textContent = text;
    element.classList.toggle("danger", error);
    if (text && settings.open) element.scrollIntoView({ block: "nearest" });
  }

  function integrationButton(label, style, action) {
    const button = document.createElement("button");
    button.className = style;
    button.textContent = label;
    button.onclick = action;
    return button;
  }

  function showClients(data) {
    $("clients").replaceChildren();
    for (const [key, name] of Object.entries(clientNames)) {
      const status = data.clients[key];
      const section = document.createElement("section");
      section.className = "integration";
      const row = document.createElement("div");
      row.className = "integration-row";
      const info = document.createElement("div");
      const heading = document.createElement("h3");
      heading.textContent = name;
      const label = document.createElement("small");
      label.textContent = clientStatus[status];
      label.dataset.state = status;
      info.append(heading, label);
      row.append(info);
      section.append(row);
      if (status === "available" || status === "configured") {
        const connect = status === "available";
        const action = connect ? "Connect" : "Disconnect";
        const button = integrationButton(action, connect ? "secondary" : "plain danger", () => {
          const detail = connect
            ? "Daily Tracker will add daily_tracker to " + name + " settings. This allows access to your task history, tasks and timers. Restart " + name + " to apply the change."
            : "This removes daily_tracker from " + name + " settings. Quit and restart " + name + " to end access. Your tasks and history will stay on this computer.";
          confirmAction(action + " " + name + "?", detail, action, () => manage(key, action.toLowerCase()));
          $("confirm-action").classList.toggle("destructive", !connect);
          $("confirm").addEventListener("close", () => $("confirm-action").classList.add("destructive"), { once: true });
        });
        button.setAttribute("aria-label", action + " " + name);
        row.append(button);
      }
      if (status === "configured" || status === "manual") {
        const test = integrationButton("Test connection", "plain test", () => manage(key, "test"));
        test.setAttribute("aria-label", "Test connection for " + name);
        section.append(test);
      }
      $("clients").append(section);
    }
    $("mcp-config").value = JSON.stringify(data.config, null, 2);
    $("configure").hidden = false;
  }

  async function manage(client, action) {
    if (busy) return;
    busy = true;
    const controls = () => settings.querySelectorAll("button:not(.close):not(#drive button)");
    controls().forEach(button => button.disabled = true);
    integrationMessage(action === "test" ? "Testing the local MCP server…" : "");
    try {
      const data = await request("/integrations", action ? { client, action } : null);
      showClients(data);
      const name = clientNames[client] || "your tool";
      const messages = {
        configured: "Restart " + name + " to load daily_tracker.",
        disconnected: "Restart " + name + " to finish disconnecting.",
        tested: "The local server listed all five tools and read test data. To verify access, ask " + name + " to use daily_tracker to read today’s tasks.",
        failed: "The local MCP test failed. Check the Daily Tracker installation.",
        unchanged: "Settings may have changed. Check the current configuration before trying again."
      };
      integrationMessage(messages[data.result], ["unchanged", "failed"].includes(data.result));
    } catch {
      integrationMessage("Couldn’t check settings. Close the client and reopen Settings to try again.", true);
    } finally {
      busy = false;
      controls().forEach(button => button.disabled = false);
    }
  }

  $("settings").onclick = () => {
    $("manual").hidden = true;
    $("configure").setAttribute("aria-expanded", "false");
    if (!busy) {
      $("clients").replaceChildren();
      $("configure").hidden = true;
      manage();
    }
    settings.showModal();
    driveAction();
  };
  settings.addEventListener("close", refresh);
  $("configure").onclick = () => {
    $("manual").hidden = !$("manual").hidden;
    $("configure").setAttribute("aria-expanded", String(!$("manual").hidden));
    integrationMessage();
    if (!$("manual").hidden) $("manual").scrollIntoView({ block: "nearest" });
  };
  $("test-mcp").onclick = () => manage("other", "test");
  $("copy-config").onclick = async () => {
    try {
      await navigator.clipboard.writeText($("mcp-config").value);
      integrationMessage("Configuration copied.");
    } catch {
      $("mcp-config").select();
      integrationMessage("Press Ctrl+C to copy the selected configuration.");
    }
  };
