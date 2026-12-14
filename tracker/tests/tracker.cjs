// Run after the build. Firefox tests file:// in a new profile, Chromium receives
// the identical HTML from Playwright's local route while the network is offline.
const { chromium, firefox } = require("playwright");
const { strict: assert } = require("node:assert");
const { readFileSync, mkdtempSync } = require("node:fs");
const { tmpdir } = require("node:os");
const { resolve, join } = require("node:path");
const { pathToFileURL } = require("node:url");
const file = resolve(__dirname, "../../Daily-Tracker.html");
const testFirefox = process.argv.includes("--firefox");
const desktopOnly = process.argv.includes("--desktop");
const url = testFirefox ? pathToFileURL(file).href : "http://localhost:3000/";
const temp = mkdtempSync(join(tmpdir(), "tracker-tests-"));
const start = "2026-12-11T10:42:00+05:00";
let time = start;
const errors = [];
const options = { offline: true, timezoneId: "Asia/Karachi", viewport: {width: 1440, height: 1107} };
let context, browser, p;
async function launch() {
  if (testFirefox) {
    context = await firefox.launchPersistentContext(join(temp, "profile"), {headless:true,...options});
  } else {
    browser = await chromium.launch({executablePath:process.env.CHROMIUM_PATH || "/usr/bin/chromium"});
    context = await browser.newContext(options);
    await context.route(url, route => route.fulfill({path: file, contentType: "text/html"}));
  }
  context.setDefaultTimeout(5500);
  context.on("request", req => {
    if (req.url() !== url && !req.url().startsWith("data:")) errors.push("External request " + req.url());
  });
}
async function openPage() {
  p = await context.newPage();
  p.on("pageerror", e => errors.push(String(e)));
  await p.clock.setFixedTime(new Date(time));
  await p.goto(url);
  await p.evaluate(() => document.fonts.ready);
  assert.equal(await p.locator("#storage-warning").isVisible(), false);
}
const click = selector => p.locator(selector).first().click();
const text = selector => p.locator(selector).first().textContent();
const fill = (id, value) => p.locator("#" + id).fill(value);
const names = () => p.locator(".task-name").allTextContents();
const stored = () => p.evaluate(() => JSON.parse(localStorage.getItem("daily-tracker.v1")));
const setTime = async date => {
  time = date;
  await p.clock.setFixedTime(new Date(date));
  // Bring a sleeping tab back to the foreground.
  await p.evaluate(() => window.dispatchEvent(new Event("pageshow")));
};
async function screenshot(label) {
  await p.mouse.move(0,0);
  await p.screenshot({path:join(temp, label + ".png"), fullPage:true, animations:"disabled"});
}

async function checkClockMotion() {
  const ring = p.locator("#seconds-ring");
  const clock = p.locator("#clock");
  const startMs = Date.parse(start);
  assert.equal(await ring.locator("path").count(), 60);
  assert.equal(await p.locator("#second-hand").count(), 0);
  // Freeze the incoming bar at a known point independent of test runner speed.
  const litBars = ms => ring.evaluate((el, ms) => {
    for (const animation of el.getAnimations({subtree: true})) {
      animation.pause();
      animation.currentTime = ms;
    }
    return Array.from(el.children, bar => {
      const style = getComputedStyle(bar);
      return style.visibility === "visible" && parseFloat(style.strokeWidth) > 0;
    });
  }, ms);
  const expected = n => Array.from({length: 60}, (_, i) => i < n);
  for (let s = 0; s <= 60; s++) {
    await setTime(new Date(startMs + s * 1000));
    assert.deepEqual(await litBars(300), expected(s % 60), "Wrong bar count at " + s);
    assert.equal(await text("#clock"), s < 60 ? "10:42" : "10:43");
    if (s === 59) assert.deepEqual(await litBars(975), expected(60));
  }
  await setTime(new Date(startMs + 15750));
  await p.reload();
  assert.equal(await clock.getAttribute("datetime"), "10:42:15");
  assert.equal(await ring.locator(".current").evaluate(el => getComputedStyle(el).animationDelay), "-0.75s");
  assert.deepEqual(await litBars(0), expected(16));
  await p.emulateMedia({reducedMotion:"reduce"});
  assert.deepEqual(await litBars(900), expected(15));
  assert.equal(await text("#clock"), "10:42");
  assert.equal(await clock.evaluate(el => getComputedStyle(el, "::after").content), "none");
  await p.locator(".clock").screenshot({path:join(temp, "reduced-motion.png")});
  await p.emulateMedia({reducedMotion:"no-preference"});
  await setTime(start);
  assert.deepEqual(await litBars(0), expected(0));
  console.log("Clockwise bars, full ring, minute rollover, reload and reduced motion passed");
}

async function checkScrolling() {
  const box = selector => p.locator(selector).boundingBox();
  const viewport = p.locator("#history-viewport");
  const waitForEdge = edge => p.waitForFunction(edge => {
    const el = document.querySelector("#history-viewport");
    const thumb = document.querySelector("#history-thumb").getBoundingClientRect();
    const target = edge === "top" ? 0 : el.scrollHeight - el.clientHeight;
    return Math.abs(el.scrollTop - target) < 1 &&
      Math.abs(thumb[edge] - el.getBoundingClientRect()[edge]) < 1;
  }, edge);
  const heading = await box("#history-title");
  const rail = await box("#history-track");
  assert.deepEqual([rail.x,rail.y,rail.width,rail.height].map(Math.round),[1365,632,6,327]);
  assert.equal(Math.round((await box("#history-entries")).width),325);
  await viewport.hover();
  await p.mouse.wheel(0, 240);
  await waitForEdge("bottom");
  assert.deepEqual(await box("#history-title"),heading);
  assert.deepEqual(await box("#history-track"),rail);
  await viewport.press("Home");
  await waitForEdge("top");
  await p.mouse.move(rail.x+3,rail.y+10);
  await p.mouse.down();
  await p.mouse.move(rail.x-12,rail.y+120,{steps:6});
  await p.mouse.up();
  await waitForEdge("bottom");
  await p.mouse.click(rail.x+3,rail.y+4);
  await waitForEdge("top");
  assert.equal(await p.evaluate(()=>window.scrollY),0);
  // Populate more than two distinct weeks in the isolated test profile.
  await p.evaluate(() => {
    const days = {};
    for (const day of ["2026-12-01","2026-11-24","2026-10-05","2025-06-10"]) {
      days[day] = [{id:"example", name:"Planning", ms:900000, done:true}];
    }
    localStorage.setItem("daily-tracker.v1", JSON.stringify({version:1,days,running:null}));
  });
  await p.reload();
  assert.equal(await p.locator("#past-weeks .entry").count(),4);
  await viewport.press("End");
  await waitForEdge("bottom");
  await click("#past-weeks .entry:last-child");
  assert.equal(await text("#summary-title"),"Jun 9–15, 2025");
  assert.equal(await text("#week-total"),"15m in total · 1 day with activity");
  await click("#summary .close");
  await p.evaluate(()=>localStorage.removeItem("daily-tracker.v1"));
  await p.reload();
  console.log("History geometry, wheel, keyboard, dragging, track clicks and older weeks passed");
}

async function checkTimerReset() {
  const first = p.locator(".row").first();
  const reset = first.getByRole("button", {name: "Reset timer for Content Creation"});
  assert.equal(await p.locator(".play + .reset").count(), 7);
  assert.equal(await p.locator(".reset:disabled").count(), 6);
  await click(".row:nth-child(2) .play");
  await setTime("2026-12-11T10:42:16+05:00");
  const before = await stored();
  await reset.click();
  assert.match(await text("#confirm-detail"), /Content Creation/);
  await click("#confirm .cancel");
  assert.deepEqual(await stored(), before);
  await reset.press("Enter");
  await click("#confirm-action");
  assert.equal(await text(".duration"), "0m");
  assert.ok(await reset.isDisabled());
  assert.deepEqual((await stored()).running, before.running);
  assert.equal(await text(".total"), "Total · 10s");

  await click(".running .reset");
  await p.keyboard.press("Escape");
  await setTime("2026-12-11T10:42:18+05:00");
  assert.equal(await text(".running .duration"), "00:12");
  await click(".running .reset");
  await click("#confirm-action");
  assert.equal((await stored()).running, null);
  assert.ok(await p.locator("#pause").isHidden());
  assert.equal(await p.locator(".play:focus").count(), 1);
  await p.reload();
  assert.equal(await text(".total"), "Total · 0m");
  assert.equal(await p.locator(".reset:disabled").count(), 7);

  await click(".play");
  await setTime("2026-12-11T10:42:21+05:00");
  await click(".check");
  assert.equal(await text(".done .duration"), "3s");
  await reset.click();
  await click("#confirm-action");
  assert.equal(await text(".done .duration"), "0m");
  assert.equal(await text("#progress"), "1 of 7 done");
  console.log("Per-task resets, cancellation, completion, totals and persistence passed");
}

async function run() {
  console.log("Testing", url, "in", temp);
  await launch();
  await openPage();
  const starters = ["Content Creation", "My Website", "Website redesign",
                    "Cold Outreach", "Designing", "Resting", "Planning"];
  assert.deepEqual(await names(), starters);
  assert.equal(await text("#range"), "Dec 7–13, 2026");
  assert.equal(await text(".day[aria-pressed=true] strong"), "11");
  assert.equal(await text("#clock"), "10:42");
  assert.equal(await text(".total"), "Total · 0m");
  assert.equal(await stored(), null);
  const dial = await p.locator(".dial").boundingBox();
  assert.deepEqual([dial.x, dial.y, dial.width, dial.height].map(Math.round), [1016,148,372,372]);
  const angles = await p.locator("#seconds-ring path").evaluateAll(bars =>
    bars.map(bar => bar.transform.baseVal.getItem(0).angle));
  assert.deepEqual(angles, Array.from({length:60}, (_,i) => i * 6 + 3));
  await checkClockMotion();
  assert.ok(await p.evaluate(() => Array.from(document.fonts).every(f => f.status === "loaded")));
  assert.deepEqual(await p.locator(".history").evaluate(el => {
    const { x,y,width,height } = el.getBoundingClientRect();
    return [x,y,width,height].map(Math.round);
  }), [1010,555,383,426]);
  const css = (selector, key) => p.locator(selector).first().evaluate((el, k) => getComputedStyle(el)[k], key);
  assert.equal(await css(".task", "backgroundColor"), "rgb(221, 244, 191)");
  assert.equal(await css(".task", "borderRadius"), "10px");
  assert.equal(await css(".day .long", "fontSize"), "16px");
  assert.equal(await css(".duration", "fontSize"), "24px");
  assert.equal(await css(".history .entry-total", "fontSize"), "16px");
  assert.equal(await p.locator(".clock-label, .clock-caption, .time-label, .history p, .history button#backups").count(), 0);
  await screenshot("first");
  await checkScrolling();
  const sizes = [[1440,900],[1366,768],[1366,640],[1280,600],[1280,800],[1024,768],[880,768],[871,600]];
  if (!desktopOnly) sizes.push([768,1024],[390,844],[320,580]);
  for (const [width,height] of sizes) {
    await p.setViewportSize({width,height});
    const metrics = await p.evaluate(() => {
      const tools = document.querySelector(".task-tools").getBoundingClientRect();
      return { bottom:tools.bottom, width:document.documentElement.scrollWidth };
    });
    assert.ok(metrics.width <= width);
    if (width >= 871) assert.ok(metrics.bottom < height + 1);
  }
  await p.setViewportSize({width:1366,height:768});
  console.log("First launch, offline assets and responsive layout passed");
  await p.locator(".task-name").first().hover();
  await p.waitForFunction(() => getComputedStyle(document.querySelector(".play")).opacity === "1");
  await p.mouse.move(0,0);
  await p.locator(".check").first().focus();
  await p.waitForFunction(() => getComputedStyle(document.querySelector(".check")).opacity === "1");
  await click(".play");
  await setTime("2026-12-11T10:42:06+05:00");
  await click("#pause");
  await p.reload();
  assert.deepEqual(await names(), starters);
  assert.equal(await text(".duration"),"6s");
  await checkTimerReset();
  await p.evaluate(() => localStorage.removeItem("daily-tracker.v1"));
  await setTime(start);
  await p.reload();
  await click("#fresh");
  assert.equal(await p.locator("#keep").isChecked(), false);
  await fill("names", "   \n ");
  await click("#submit-plan");
  assert.equal(await p.locator("#planner .error").isVisible(), true);
  await fill("names", "a".repeat(251));
  await click("#submit-plan");
  assert.equal(await p.locator("#planner .error").isVisible(), true);
  await fill("names","  Write a script \n\n Call the designer \n Review <brief> & notes ");
  await screenshot("planner");
  await click("#submit-plan");
  assert.deepEqual(await names(), ["Write a script","Call the designer","Review <brief> & notes"]);
  await p.keyboard.press("n");
  await fill("names","Walk");
  await click("#submit-plan");
  assert.equal((await names()).length,4);
  await click(".play");
  await setTime("2026-12-11T10:42:45+05:00");
  assert.equal(await text(".running .duration"), "00:45");
  await p.close();
  if (testFirefox) {
    await context.close();
    await launch();
  }
  time = "2026-12-11T10:43:25+05:00";
  await openPage();
  assert.equal(await text(".running .duration"), "01:25");
  await click(".row:nth-child(2) .play");
  assert.equal(await p.locator(".running").count(),1);
  assert.equal(await text(".duration"),"1m");
  await setTime("2026-12-11T10:43:35+05:00");
  await screenshot("live");
  await click(".row:nth-child(2) .check");
  assert.equal(await text(".done .duration"),"10s");
  assert.equal(await text("#progress"),"1 of 4 done");
  assert.equal((await stored()).running,null);
  console.log("Batch add, validation, timer switch, persistence and completion passed");
  await click(".duration");
  await fill("name","Create new content");
  await fill("hours","1");
  await fill("minutes","25");
  await fill("seconds","0");
  await screenshot("editing");
  await click("#edit-form .primary");
  assert.equal(await text(".task-name"), "Create new content");
  assert.equal(await text(".duration"), "1h 25m");
  await click(".play");
  await setTime("2026-12-11T10:43:55+05:00");
  await click(".task-name");
  assert.ok(await p.locator("#hours").isDisabled());
  await click("#pause-edit");
  assert.equal(await p.locator("#seconds").inputValue(),"20");
  await click("#edit-form .primary");
  await click(".row:last-child .task-name");
  await click("#remove");
  await click("#confirm .cancel");
  assert.equal((await names()).length,4);
  await click("#remove");
  await click("#confirm-action");
  assert.equal((await names()).length,3);
  await click(".day:nth-child(6)");
  assert.equal(await p.locator("#empty").isVisible(),true);
  await click("#reuse");
  await click("#submit-plan");
  assert.equal((await names()).length,3);
  assert.equal(await text(".total"),"Total · 0m");
  assert.equal(await text("#progress"),"0 of 3 done");
  await click("#today");
  assert.equal(await text(".total"),"Total · 1h 25m");
  await click("#previous");
  assert.equal(await text("#range"),"Nov 30 – Dec 6, 2026");
  await click("#plan");
  await fill("names","Previous Friday review");
  await click("#submit-plan");
  await click(".duration");
  await fill("minutes","35");
  await click("#edit-form .primary");
  assert.equal(await text("#past-weeks .entry-total"),"35m");
  await click("#past-weeks .entry");
  assert.equal(await p.locator("#week-days .entry").count(),7);
  assert.equal(await text("#week-total"),"35m in total · 1 day with activity");
  await click("#week-days .entry:nth-child(5)");
  assert.equal(await text(".task-name"),"Previous Friday review");
  await click("#range");
  await fill("date","2027-01-02");
  await click("#jump-form .primary");
  assert.equal(await text("#range"),"Dec 28 – Jan 3, 2027");
  await click("#past-days .entry:has-text('Previous Friday')");
  assert.equal(await text(".duration"),"35m");
  await click("#today");
  console.log("Editing, deletion, copying, dates and weekly history passed");
  await click("#backups");
  const downloading = p.waitForEvent("download");
  await click("#export");
  const backup = await downloading;
  const bytes = readFileSync(await backup.path());
  assert.deepEqual(JSON.parse(bytes.toString()), await stored());
  await click("#data .close");
  await click(".check");
  const before = await stored();
  await click("#backups");
  const upload = data => p.locator("#backup-file").setInputFiles({
    name:"tracker.json",mimeType:"application/json",buffer: data
  });
  await upload(Buffer.from('{"version":1,"days":{"oops":[]},"running":null}'));
  await p.locator("#data .error").waitFor({state:"visible"});
  assert.deepEqual(await stored(), before);
  await upload(bytes);
  await click("#confirm .cancel");
  assert.deepEqual(await stored(), before);
  await upload(bytes);
  await click("#confirm-action");
  assert.deepEqual(await stored(), JSON.parse(bytes.toString()));
  console.log("Backup export, validation, cancel and restore passed");
  await setTime("2026-12-11T23:59:55+05:00");
  await click(".row:last-child .play");
  await setTime("2026-12-12T00:01:00+05:00");
  assert.equal((await stored()).running,null);
  assert.equal((await stored()).days["2026-12-11"][2].ms,5000);
  assert.equal(await text("#clock"),"00:01");
  assert.equal(await text(".total"),"Total · 0m");
  assert.equal(await text(".day[aria-pressed=true] strong"),"12");
  await click("#past-days .entry");
  assert.equal(await text(".row:last-child .duration"),"5s");
  assert.equal(await text(".total"),"Total · 1h 25m");
  await setTime("2026-12-13T07:30:00+05:00");
  await click("#today");
  assert.equal(await p.locator("#empty").isVisible(),true);
  await screenshot("new-day");
  await click("#plan");
  await fill("names", "x".repeat(250));
  await click("#submit-plan");
  if (!desktopOnly) {
    await p.setViewportSize({width:320,height:640});
    assert.ok(await p.evaluate(() => document.documentElement.scrollWidth <= 320));
    await screenshot("narrow");
  }
  assert.ok(await p.evaluate(() => document.documentElement.scrollWidth <= innerWidth));
  console.log("Midnight, history and long task names passed");
  await p.evaluate(() => localStorage.setItem("daily-tracker.v1", "unreadable"));
  await p.reload();
  assert.equal(await p.locator("#storage-warning").isVisible(),true);
  await click(".check");
  assert.equal(await p.evaluate(() => localStorage.getItem("daily-tracker.v1")), "unreadable");
  console.log("Unreadable local records were preserved");
  assert.deepEqual(errors, []);
}

run().catch(async e => {
  console.error(e, errors);
  if(p && !p.isClosed()) await screenshot("failure").catch(() => {});
  process.exitCode = 1;
}).finally(async () => {await context?.close(); await browser?.close();});
