"use strict";
// Runs the real app with throwaway settings against a server: node test/smoke.js http://127.0.0.1:11999
const { spawn } = require("node:child_process"), fs = require("node:fs"), os = require("node:os"), path = require("node:path"), assert = require("node:assert");
const server = process.argv[2] || "http://127.0.0.1:11999", port = 9444, dir = fs.mkdtempSync(path.join(os.tmpdir(), "trove-smoke-")), root = path.join(__dirname, "..");
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
let child;
const start = () => { child = spawn(require("electron"), [root, `--user-data-dir=${dir}`, `--remote-debugging-port=${port}`], { stdio: "inherit" }); };
const stop = () => new Promise((r) => { child.once("exit", r); child.kill(); });
async function page() { for (let i = 0; i < 60; i++) { try { const t = (await (await fetch(`http://127.0.0.1:${port}/json`)).json()).find((x) => x.type === "page"); if (t) return t; } catch { /* starting */ } await sleep(250); } throw new Error("the app never opened a page"); }
async function cdp(method, params) { const t = await page(); return new Promise((ok, no) => { const ws = new WebSocket(t.webSocketDebuggerUrl); const late = setTimeout(() => { ws.close(); no(new Error("no answer to " + method)); }, 8000);
  ws.onopen = () => ws.send(JSON.stringify({ id: 1, method, params })); ws.onmessage = (e) => { const m = JSON.parse(e.data); if (m.id === 1) { clearTimeout(late); ws.close(); m.error ? no(new Error(m.error.message)) : ok(m.result); } }; ws.onerror = () => no(new Error("lost the page")); }); }
const js = async (expression) => { const r = await cdp("Runtime.evaluate", { expression, awaitPromise: true, returnByValue: true, userGesture: true }); if (r.exceptionDetails) throw new Error(JSON.stringify(r.exceptionDetails)); return r.result.value; };
async function until(what, expression) { for (let i = 0; i < 40; i++) { try { if (await js(expression)) { console.log("ok  ", what); return; } } catch { /* between pages */ } await sleep(250); } throw new Error("FAILED: " + what + " at " + (await page()).url); }
const type = (address) => js(`(()=>{document.querySelector("#address").value=${JSON.stringify(address)};document.querySelector("form").requestSubmit()})()`);
(async () => {
  start();
  await until("first run asks for the server", `location.protocol==="file:" && !!document.querySelector("#address")`);
  await type("two words"); await until("refuses a bad address", `/doesn't look like/.test(document.querySelector("#problem").textContent)`);
  await type("127.0.0.1:9"); await until("says when it can't reach a server", `/Can't reach/.test(document.querySelector("#problem").textContent)`);
  await type(server); await until("opens the server's web app", `location.origin===${JSON.stringify(new URL(server).origin)} && document.querySelector("#root")?.childElementCount>0`);
  assert.equal(await js(`typeof window.trove + typeof require + typeof process`), "undefinedundefinedundefined"); console.log("ok   the web app gets no bridge");
  await js(`document.title`); if (process.argv[3]) { await sleep(1500); fs.writeFileSync(process.argv[3], Buffer.from((await cdp("Page.captureScreenshot", {})).data, "base64")); }
  assert.equal(await js(`fetch(${JSON.stringify(new URL(server).origin)}+"/api/v1/auth/status").then(r=>r.status)`), 200);
  await stop(); start();
  await until("remembers the server next time", `location.origin===${JSON.stringify(new URL(server).origin)}`);
  await stop(); fs.writeFileSync(path.join(dir, "settings.json"), JSON.stringify({ server: "http://127.0.0.1:9/" })); start();
  await until("explains when the saved server is down", `location.protocol==="file:" && /Can't reach/.test(document.querySelector("#problem").textContent) && document.querySelector("#address").value==="http://127.0.0.1:9/"`);
  console.log("all passed");
})().catch((e) => { console.error(e.message); process.exitCode = 1; }).finally(async () => { if (child && child.exitCode === null) await stop(); fs.rmSync(dir, { recursive: true, force: true }); });
