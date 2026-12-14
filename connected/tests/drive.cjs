// Exercise the real loopback API and settings UI with the offline drive_fixture.py.
const assert = require("node:assert/strict");
const { spawn } = require("node:child_process");
const { once } = require("node:events");
const { createInterface } = require("node:readline");
const { join } = require("node:path");
const { chromium } = require("playwright");

async function exercise(browser, url) {
  const page = await browser.newPage({ viewport: { width: 1440, height: 900 } });
  page.setDefaultTimeout(7000);
  const errors = [];
  page.on("pageerror", error => errors.push(String(error)));
  await page.route("**/*", route => {
    if (route.request().url().startsWith(url)) return route.continue();
    errors.push("Unexpected external request");
    return route.abort();
  });
  const headers = { "X-Tracker": "1" };
  const read = async () => (await fetch(url + "state", { headers })).json();
  const click = selector => page.locator(selector).click();
  const show = selector => page.locator(selector).waitFor();
  async function action(selector) {
    const response = page.waitForResponse(r => r.url() === url + "drive" && r.request().method() === "POST");
    await click(selector);
    const result = await response;
    assert.equal(result.status(), 200, selector + " failed");
    await result.finished();
  }
  async function fits(width) {
    await page.setViewportSize({ width, height: 700 });
    assert(await page.locator("#integrations").evaluate(el => el.scrollWidth <= el.clientWidth),
      "Drive settings overflow at " + width);
  }
  const before = await read();
  assert.equal((await fetch(url + "drive")).status, 403);
  for (const origin of [undefined, "https://example.invalid"]) {
    const denied = await fetch(url + "drive", {
      method: "POST",
      headers: { ...headers, "Content-Type": "application/json", ...(origin ? { Origin: origin } : {}) },
      body: JSON.stringify({ action: "connect" })
    });
    assert.equal(denied.status, 403);
  }
  await page.goto(url);
  await show(".row");
  await click("#settings");
  await show("#drive-connect");
  assert(!await page.isVisible("#drive-backup"));
  await action("#drive-connect");
  await show("#drive-backup");
  assert(!await page.isVisible("#drive-disable"));

  await page.selectOption("#drive-day", "3");
  await page.fill("#drive-time", "17:42");
  await action("#drive-save");
  await show("#drive-disable");
  const last = () => page.locator("#drive-last").textContent();
  const previous = await last();
  await action("#drive-backup");
  await page.waitForFunction(value => document.querySelector("#drive-last").textContent !== value, previous);
  const firstTimestamp = await last();
  assert(firstTimestamp.trim());
  assert.deepEqual(await read(), before);

  // Reopen from scratch and check that saving a schedule survived the page reload.
  await page.reload();
  await show(".row");
  await click("#settings");
  await show("#drive-disable");
  assert.equal(await page.inputValue("#drive-day"), "3");
  assert.equal(await page.inputValue("#drive-time"), "17:42");
  assert.equal(await last(), firstTimestamp);
  await action("#drive-disable");
  await page.locator("#drive-disable").waitFor({ state: "hidden" });
  await page.keyboard.press("Escape");
  await click("#add");
  await page.fill("#names", "Designing");
  await click("#submit-plan");
  await page.locator(".task-name", { hasText: "Designing" }).waitFor();
  await click("#settings");
  await action("#drive-backup");
  const after = await read();
  assert(after.revision > before.revision);
  await click("#drive-history");
  const rows = page.locator("#drive-list button");
  await rows.nth(1).waitFor();
  assert.equal(await rows.count(), 2);
  for (const width of [320, 375, 600, 768, 1024]) await fits(width);

  await rows.last().click();
  await click("#confirm .cancel");
  assert.deepEqual(await read(), after);
  await rows.last().click();
  await action("#confirm-action");
  await page.locator("#integrations").waitFor({ state: "hidden" });
  const restored = await read();
  assert.deepEqual(restored.state, before.state);
  assert(restored.revision > after.revision);
  await page.locator(".task-name", { hasText: "Designing" }).waitFor({ state: "hidden" });

  await click("#settings");
  await show("#drive-backup");
  await page.selectOption("#drive-day", "6");
  await page.fill("#drive-time", "00:00");
  await action("#drive-save");
  await show("#drive-disable");
  await click("#drive-disconnect");
  await click("#confirm .cancel");
  await show("#drive-disable");
  await click("#drive-disconnect");
  await action("#confirm-action");
  await show("#drive-connect");
  assert(!await page.isVisible("#drive-backup"));
  assert.deepEqual(await read(), restored);
  assert.deepEqual(errors, []);
}

async function run() {
  const fixture = spawn(process.env.PYTHON || "python3", ["-B", join(__dirname, "drive_fixture.py")],
    { stdio: ["pipe", "pipe", "inherit"] });
  const exited = once(fixture, "exit");
  const lines = createInterface({ input: fixture.stdout })[Symbol.asyncIterator]();
  let browser;
  try {
    const { value: url } = await Promise.race([lines.next(), exited.then(() => { throw Error("Fixture failed"); })]);
    assert.match(url, /^http:\/\/127\.0\.0\.1:\d+\/$/);
    browser = await chromium.launch({ executablePath: process.env.CHROMIUM_PATH });
    await exercise(browser, url);
  } finally {
    fixture.stdin.end();
    await browser?.close();
  }
  const events = JSON.parse((await lines.next()).value);
  assert.equal((await exited)[0], 0);
  assert.deepEqual(events.jobs.filter(Boolean), [[3, "17:42"], [6, "00:00"]]);
  assert.equal(events.jobs[events.jobs.findIndex(Boolean) + 1], null);
  assert.equal(events.jobs.at(-1), null);
  assert.equal(events.backups, 2);
  assert.equal(events.connected, false);
  console.log("Drive fixture passed. Access checks, weekly schedule, two backups, restore, layout and disconnect.");
}
run().catch(error => { console.error(error); process.exitCode = 1; });
