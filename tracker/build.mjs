// Build a single local HTML document with no runtime requests or dependencies.
import { readFileSync, writeFileSync } from "node:fs";
const read = path => readFileSync(new URL(path, import.meta.url));
const source = path => read(path).toString("utf8");
const asset = (path, type) => "data:" + type + ";base64," + read(path).toString("base64");

const styles = source("style.css").replaceAll(/assets\/[\w-]+\.woff2/g, path => asset(path, "font/woff2"));
const licenses = ["inter", "ibm-plex-mono"].map(name => source("assets/" + name + "-license.txt"));
const app = source("index.html")
  .replace('<link rel="stylesheet" href="style.css">', () => "<style>\n" + styles + "</style>")
  .replace('<script src="app.js"></script>', () => "<script>\n" + source("app.js") + "</script>")
  .replace("</body>", () => "<!-- Font licenses\n" + licenses.join("\n") + "\n-->\n</body>");
writeFileSync(new URL("../Daily-Tracker.html", import.meta.url), app);
