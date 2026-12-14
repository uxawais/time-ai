// Preserve the standalone download and reuse its exact templates, styles and clock.
import {readFileSync, writeFileSync} from "node:fs";
const read = p => readFileSync(new URL(p,import.meta.url),"utf8");
let html = read("../Daily-Tracker.html");
function edit(a,b) {
  const before = html;
  html = html.replace(a,() => b);
  if (before === html) throw Error("Tracker changed. Review " + a);
}
edit("default-src 'none';", "default-src 'none'; connect-src 'self';");
edit("Tasks stay in this browser on this device. Export a backup before moving the file, switching browsers or clearing browser data.",
     "Tasks stay in the local SQLite database. Export a backup before moving to another computer.");
edit("</style>", read("integrations.css")+"\n</style>");
edit("input:not([type=checkbox]), textarea {", "input:not([type=checkbox]), textarea, #drive-day {");
edit('    <nav class="week"', read("integrations.html")+'\n    <nav class="week"');
edit('  const storageKey = "daily-tracker.v1";', "");
edit(/  function load\(\) \{[\s\S]*?(?=  const hasStarters)/,read("sync.js")+"\n");
edit(/  window.addEventListener\("storage"[\s\S]*?(?=  let nextTick;)/,"");
edit("  load();\n  syncClock();\n  render();","  loadDatabase();");
edit("  let nextTick;", read("integrations.js")+"\n"+read("drive.js")+"\n  let nextTick;");
writeFileSync(new URL("app.html",import.meta.url),html);
