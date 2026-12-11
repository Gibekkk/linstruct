// Open a page in headless Chromium through the DevTools protocol, wait, then print one JSON line:
// {"value": <result of EXPR>, "errors": [...uncaught exceptions...]}.  Used by test_browser.py.
import { spawn } from "node:child_process";
const [chrome, url, waitMs, expr] = process.argv.slice(2);
const port = 9400 + Math.floor(Math.random() * 500);
const p = spawn(chrome, ["--no-sandbox", "--headless", "--enable-unsafe-swiftshader", "--use-angle=swiftshader",
  `--remote-debugging-port=${port}`, `--user-data-dir=${process.env.PROFILE_DIR}`, "--window-size=800,600", "about:blank"],
  { stdio: ["ignore", "ignore", "ignore"] });
const sleep = ms => new Promise(r => setTimeout(r, ms));
let list = null;
for (let i = 0; i < 50 && !list; i++) {
  await sleep(200);
  try { list = await (await fetch(`http://127.0.0.1:${port}/json/list`)).json(); } catch { }
}
const ws = new WebSocket(list.find(t => t.type === "page").webSocketDebuggerUrl);
let id = 0; const pending = new Map(); const errors = [];
const send = (method, params = {}) => new Promise(res => { const i = ++id; pending.set(i, res); ws.send(JSON.stringify({ id: i, method, params })); });
ws.onmessage = ev => {
  const m = JSON.parse(ev.data);
  if (m.id && pending.has(m.id)) { pending.get(m.id)(m.result || m.error); pending.delete(m.id); return; }
  if (m.method === "Runtime.exceptionThrown") {
    const d = m.params.exceptionDetails;
    errors.push(`${d.exception?.description || d.text} (${d.url}:${d.lineNumber})`);
  }
};
await new Promise(r => ws.onopen = r);
await send("Runtime.enable");
await send("Page.navigate", { url });
await sleep(Number(waitMs));
const r = await send("Runtime.evaluate", { expression: expr, returnByValue: true });
if (process.env.SHOT) {
  const shot = await send("Page.captureScreenshot", { format: "png" });
  (await import("node:fs")).writeFileSync(process.env.SHOT, Buffer.from(shot.data, "base64"));
}
console.log(JSON.stringify({ value: r.result?.value ?? null, errors }));
ws.close(); p.kill();
process.exit(0);
