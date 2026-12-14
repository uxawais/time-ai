// Pass the portable 7z.exe path. Exercise the EXE payload without running an installer.
const { chromium } = require("playwright");
const assert = require("node:assert/strict");
const { mkdtempSync, mkdirSync, readFileSync, writeFileSync, existsSync, readdirSync } = require("node:fs");
const { resolve, join } = require("node:path");
const { tmpdir } = require("node:os");
const { spawn, execFileSync } = require("node:child_process");
const { once } = require("node:events");
const dir = mkdtempSync(join(tmpdir(), "tracker windows "));
const app = join(dir, "app");
const exe = join(app, "python.exe");
const codex = join(dir, ".codex", "config.toml");
const claude = join(dir, "Claude", "claude_desktop_config.json");
const env = { ...process.env, CODEX_HOME: join(dir, ".codex"), APPDATA: dir, LOCALAPPDATA: dir, USERPROFILE: dir };
const run = (args, input) => execFileSync(exe, args, { cwd: app, env, input, encoding:"utf8" });
let proc, browser;
async function test() {
  console.log(dir);
  execFileSync(resolve(process.argv[2]), ["x",resolve(__dirname,"../../Time-AI.exe"),"-o"+dir]);
  assert(!readdirSync(app).some(name => /\.(toml|json|sqlite3)$/i.test(name)));
  assert(!existsSync(join(dir,"data")));
  const launch = [
    "import sys, desktop",
    "sys.argv.append('--install')",
    "desktop.PORT = 0",
    "desktop.open_window = lambda: print('http://127.0.0.1:%d/' % sys._getframe(1).f_locals['server'].server_port, flush=True)",
    "desktop.run()"
  ].join("\n");
  proc = spawn(exe, ["-B","-c", launch], { cwd: app, env, stdio:["ignore","pipe","inherit"] });
  const url = String((await Promise.race([once(proc.stdout,"data"), once(proc,"exit").then(()=>{throw Error("Launcher stopped")})]))[0]).trim();
  const headers = { "X-Tracker":"1", "Content-Type":"application/json" };
  const state = async () => (await fetch(url+"state", {headers})).json();
  const initial = await state();
  assert.equal(initial.revision,0);
  assert.deepEqual(await (await fetch(url+"drive", {headers})).json(), {available:false});
  for (const action of ["connect","schedule","backup","history","restore","disconnect"]) {
    const response = await fetch(url+"drive", {method:"POST",
      headers:{...headers,Origin:new URL(url).origin}, body:JSON.stringify({action})});
    assert.equal(response.status,404);
  }
  run(["-B","desktop.py","--drive-backup"]);
  assert(!readdirSync(join(dir,"data")).some(name => name.startsWith("drive")));
  assert(!existsSync(codex) && !existsSync(claude) && !existsSync(join(app,"registered")));
  for (const [origin, body, status] of [
    ["https://example.invalid", {client:"codex",action:"connect"}, 403],
    [null, {client:"codex",action:"connect"}, 403],
    [new URL(url).origin, {client:"codex",action:"connect", command:"test"}, 400],
    [new URL(url).origin, {client:"other",action:"connect"}, 400]
  ]) {
    const response = await fetch(url+"integrations", {method:"POST",headers:origin?{...headers,Origin:origin}:headers,body:JSON.stringify(body)});
    assert.equal(response.status,status);
  }
  browser = await chromium.launch({ executablePath:process.env.CHROMIUM_PATH });
  const page = await browser.newPage({viewport:{width:1440,height:1107}});
  page.setDefaultTimeout(7000);
  const errors = [];
  page.on("pageerror",e=>errors.push(String(e)));
  const click = id => page.click("#"+id);
  const button = name => page.getByRole("button",{name,exact:true}).click();
  const message = text => page.locator("#integration-status").filter({hasText:text}).waitFor();
  const shot = name => page.screenshot({path:join(dir,name+".png"),animations:"disabled"});
  await page.goto(url);
  await page.waitForSelector(".row");
  await page.evaluate(()=>document.fonts.ready);
  await shot("tracker");
  await click("settings");
  await page.waitForSelector('[data-state="missing"]');
  await page.locator("#drive-status").filter({hasText:"Disabled in this build"}).waitFor();
  assert(!await page.isVisible("#drive-connect") && !await page.isVisible("#drive-tools"));
  await page.keyboard.press("Escape");
  mkdirSync(env.CODEX_HOME);
  mkdirSync(join(dir,"Claude"));
  const codexOriginal = '# original\r\n[mcp_servers.notes]\r\ncommand="notes"\r\n';
  const claudeOriginal = { preferences:{theme:"system"},mcpServers:{notes:{command:"notes"}} };
  writeFileSync(codex,codexOriginal);
  writeFileSync(claude,JSON.stringify(claudeOriginal));
  await click("settings");
  await button("Connect Codex");
  await page.locator("#confirm .cancel").click();
  assert.equal(readFileSync(codex,"utf8"),codexOriginal);
  for (const name of ["Codex","Claude Desktop"]) {
    await button("Connect "+name);
    await click("confirm-action");
    await message("Restart "+name+" to load");
    await button("Test connection for "+name);
    await message("listed all seven");
  }
  await shot("settings");
  await click("configure");
  const config = JSON.parse(await page.inputValue("#mcp-config"));
  const entry = config.mcpServers.daily_tracker;
  assert.deepEqual(entry,{command:exe,args:[join(app,"mcp_tracker.py"), join(dir,"data")]});
  assert.deepEqual(JSON.parse(readFileSync(claude)).mcpServers.daily_tracker,entry);
  assert(readFileSync(codex,"utf8").startsWith(codexOriginal));
  await click("test-mcp");
  await message("listed all seven");
  assert.deepEqual(await state(), initial);
  for (const width of [320,375,600,768,871,1024,1366]) {
    await page.setViewportSize({width,height:700});
    assert(await page.evaluate(()=>document.querySelector("#integrations").scrollWidth<=document.querySelector("#integrations").clientWidth));
    if(width===375) await shot("manual");
    await page.keyboard.press("Escape");
    await page.waitForSelector("#settings");
    assert(await page.evaluate(()=>{
      const r=document.querySelector("#settings").getBoundingClientRect();
      return r.left>=0 && r.right<=innerWidth && [...document.querySelectorAll(".week button")].every(el=>{
        const b=el.getBoundingClientRect();
        return b.right<=r.left || b.left>=r.right || b.bottom<=r.top || b.top>=r.bottom;
      });
    }),"Settings overlaps the calendar at "+width);
    await click("settings");
    await page.waitForSelector('[data-state="configured"]');
    await click("configure");
  }
  const rpc = (name,args={}) => JSON.parse(run(entry.args,JSON.stringify({jsonrpc:"2.0",id:1,method:"tools/call",params:{name,arguments:args}})+"\n")).result.structuredContent;
  const revision=rpc("read_tracker").revision;
  const task=rpc("add_task",{name:"From MCP",revision}).task;
  await page.keyboard.press("Escape");
  await page.getByText(task.name,{exact:true}).waitFor();
  await click("settings");
  await button("Disconnect Codex");
  await click("confirm-action");
  await message("finish disconnecting");
  assert.equal(readFileSync(codex,"utf8").trim(),codexOriginal.trim());
  assert.deepEqual(JSON.parse(readFileSync(claude)).mcpServers.daily_tracker,entry);
  await button("Disconnect Claude Desktop");
  await click("confirm-action");
  await message("finish disconnecting");
  assert.deepEqual(JSON.parse(readFileSync(claude)),claudeOriginal);
  assert.equal(rpc("read_tracker").days[0].tasks[0].name,task.name);
  const change = (name, args={}) => rpc(name,{id:task.id,revision:rpc("read_tracker").revision,...args});
  change("start_timer");
  await new Promise(resolve=>setTimeout(resolve,150));
  change("rename_task",{name:"Renamed"});
  change("pause_timer");
  change("set_completion",{done:true});
  const updated=rpc("read_tracker").days[0].tasks[0];
  assert.equal(updated.name,"Renamed");
  assert(updated.done && updated.ms>0);
  change("delete_task");
  assert.equal(rpc("read_tracker").days[0].tasks.length,0);
  assert.deepEqual(errors,[]);
  console.log("EXE payload passed. Clean launch, client profiles, cancel, connect, test, manual setup, sync, disconnect, layouts.");
}
test().catch(e=>{console.error(e);process.exitCode=1}).finally(async()=>{proc?.kill();await browser?.close()});
