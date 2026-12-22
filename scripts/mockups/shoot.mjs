// Screenshots of every BeOnTrack screen, for the handbook and the blueprint mockups.
//
// Usage (with the backend on :8000 and the frontend on :5173 running, demo data loaded):
//   node scripts/mockups/shoot.mjs [output-folder]          default output: docs/screens
//
// Drives the Chrome (or Edge) installed on this computer through its built-in DevTools protocol: no packages to install.
// Chrome runs headless with a throwaway profile, so your own browser data is never touched.
// It drafts a self-appraisal and AI answers, so run it against a throwaway database, not the demo one: seed one with
//   DATABASE_URL=sqlite:///E:/BeOnTrack/backend/shots.db python -m app.seed --reset
// and start the "backend-shots" server in .claude/launch.json instead of "backend". The Learning guide is hidden in the app,
// so its screenshots (06-12, 30) are not retaken. Everything is synthetic demo data.
import { spawn } from "node:child_process";
import { existsSync, mkdirSync, mkdtempSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join, resolve } from "node:path";

const BASE = process.env.BEONTRACK_URL ?? "http://localhost:5173";
const OUT = resolve(process.argv[2] ?? "docs/screens");
const PORT = 9334;
const BROWSERS = ["C:/Program Files/Google/Chrome/Application/chrome.exe", "C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe",
  "C:/Program Files/Microsoft/Edge/Application/msedge.exe", "/usr/bin/google-chrome", "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"];
const SAMPLE_CSV = resolve("docs/samples/org/organisation_import_sample.csv");
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

const exe = BROWSERS.find((b) => existsSync(b));
if (!exe) throw new Error("No Chrome or Edge found");
mkdirSync(OUT, { recursive: true });
const profile = mkdtempSync(join(tmpdir(), "beontrack-shots-"));
const browser = spawn(exe, ["--headless=new", `--remote-debugging-port=${PORT}`, `--user-data-dir=${profile}`, "--no-first-run",
  "--no-default-browser-check", "--disable-extensions", "--hide-scrollbars", "about:blank"], { stdio: "ignore" });

let ws, nextId = 0;
const pending = new Map();
async function connect() {
  for (let i = 0; i < 50; i++) {
    try {
      const pages = await (await fetch(`http://127.0.0.1:${PORT}/json/list`)).json();
      const page = pages.find((p) => p.type === "page");
      if (page) {
        ws = new WebSocket(page.webSocketDebuggerUrl);
        await new Promise((r, j) => { ws.onopen = r; ws.onerror = j; });
        ws.onmessage = (m) => { const d = JSON.parse(m.data); if (d.id && pending.has(d.id)) { pending.get(d.id)(d); pending.delete(d.id); } };
        return;
      }
    } catch { /* browser still starting */ }
    await sleep(200);
  }
  throw new Error("Could not connect to the browser");
}
function send(method, params = {}) {
  const id = ++nextId;
  ws.send(JSON.stringify({ id, method, params }));
  return new Promise((r, j) => pending.set(id, (d) => (d.error ? j(new Error(`${method}: ${d.error.message}`)) : r(d.result))));
}
async function js(expr) {  // runs in the page; expr may use await
  const r = await send("Runtime.evaluate", { expression: `(async () => { ${expr} })()`, awaitPromise: true, returnByValue: true });
  if (r.exceptionDetails) throw new Error(r.exceptionDetails.exception?.description ?? r.exceptionDetails.text);
  return r.result.value;
}
const HELPERS = `
  window.__csrf = () => document.cookie.split('; ').find(c => c.startsWith('bot_csrf='))?.split('=')[1] ?? '';
  window.__api = async (method, path, body) => { const r = await fetch('/api' + path, { method, headers: { 'Content-Type': 'application/json', 'x-csrf-token': __csrf() },
    body: body === undefined ? undefined : JSON.stringify(body) }); return r.headers.get('content-type')?.includes('json') ? r.json() : r.text(); };
  window.__find = (text, sel = 'button, [role=tab], [role=button], a') => [...document.querySelectorAll(sel)].find(e => e.textContent.trim().includes(text) && e.offsetParent !== null);
  window.__click = (text, sel) => { const e = __find(text, sel); if (!e) throw new Error('No element with text: ' + text); e.click(); return true; };
  window.__wait = async (text, ms = 15000) => { const t0 = Date.now(); while (Date.now() - t0 < ms) { if (document.body.innerText.includes(text)) return true; await new Promise(r => setTimeout(r, 150)); } throw new Error('Timed out waiting for: ' + text); };
`;
async function helpers() { await js(HELPERS + "return true;"); }
let vp = { width: 1440, height: 900, mobile: false };
async function viewport(width, height, mobile = false) {
  vp = { width, height, mobile };
  await send("Emulation.setDeviceMetricsOverride", { width, height, deviceScaleFactor: 1, mobile });
}
async function open(path = "/") {
  await send("Page.navigate", { url: BASE + path });
  await sleep(1500);
  await helpers();
}
async function signIn(username) {
  await open("/");
  await js(`await __api('POST', '/auth/logout'); await __api('POST', '/auth/demo-login', { username: '${username}' }); return true;`);
  await open("/");
}
async function nav(label) { await js(`__click(${JSON.stringify(label)}, 'aside button'); return true;`); await sleep(1200); }
async function click(text, sel) { await js(`__click(${JSON.stringify(text)}${sel ? `, ${JSON.stringify(sel)}` : ""}); return true;`); await sleep(700); }
async function waitFor(text, ms) { await js(`return __wait(${JSON.stringify(text)}${ms ? `, ${ms}` : ""});`); await sleep(900); }
// The reopened-Jira notice loads after the page; wait for it, but carry on (with a warning) if the demo link is not in place.
async function waitReopened() {
  try { await waitFor("Reopened in Jira", 12000); }
  catch { console.warn("  warning: no 'Reopened in Jira' notice; is CONN-115 linked and reopened in the demo data?"); }
}
async function top() { await js("window.scrollTo(0, 0); document.querySelector('main')?.scrollTo?.(0, 0); return true;"); await sleep(300); }

const shots = [];
async function shot(name, caption, { full = true, maxHeight = 2600 } = {}) {
  await sleep(900);  // let fade-in animations finish
  const w = vp.width;
  let h = vp.height;
  if (full) {
    // Make the window as tall as the page, so full-height parts (the sidebar) fill the whole picture; then put it back.
    for (let i = 0; i < 2; i++) {
      const m = await send("Page.getLayoutMetrics");
      const want = Math.min(maxHeight, Math.max(vp.height, Math.ceil(m.cssContentSize.height)));
      if (want === h && i) break;
      h = want;
      await send("Emulation.setDeviceMetricsOverride", { width: w, height: h, deviceScaleFactor: 1, mobile: vp.mobile });
      await sleep(500);
    }
  }
  const r = await send("Page.captureScreenshot", { format: "png", clip: { x: 0, y: 0, width: w, height: h, scale: 1 } });
  if (full) await send("Emulation.setDeviceMetricsOverride", { width: vp.width, height: vp.height, deviceScaleFactor: 1, mobile: vp.mobile });
  writeFileSync(join(OUT, `${name}.png`), Buffer.from(r.data, "base64"));
  shots.push({ file: `${name}.png`, caption });
  console.log(`  ${name}.png  ${w}x${h}`);
}

// One failed screen logs a warning and the run carries on, so a UI change never costs every other screenshot.
async function safe(label, fn) {
  try { await fn(); } catch (e) { console.warn(`  warning: ${label} skipped: ${e.message}`); }
}
async function typeInto(selector, value) {
  await js(`const t = document.querySelector(${JSON.stringify(selector)}); const proto = t.tagName === 'TEXTAREA' ? HTMLTextAreaElement.prototype : HTMLInputElement.prototype;
    Object.getOwnPropertyDescriptor(proto, 'value').set.call(t, ${JSON.stringify(value)}); t.dispatchEvent(new Event('input', { bubbles: true })); return true;`);
  await sleep(300);
}

async function run() {
  await connect();
  await send("Page.enable");
  await send("Runtime.enable");
  await viewport(1440, 900);

  // ---- Sign-in ----
  await open("/");
  await js("await fetch('/api/auth/logout', { method: 'POST', headers: { 'x-csrf-token': __csrf() } }); return true;");
  await open("/");
  await shot("01_sign_in", "Sign in: the demo people, no password in demo mode", { full: false });

  // ---- Employee ----
  await signIn("employee.demo");
  await safe("employee home", async () => {
    await waitFor("Goal progress"); await waitReopened();
    await shot("02_employee_home", "Employee Home: reopened-Jira notice, goal progress by type, Jira, review and appraisal tiles, Stay on track, this week's work and timeline");
  });
  await safe("my goals", async () => {
    // My goals is the goal sheet. A freshly seeded person has no sheet yet, so ask the AI for one (offline stand-in on the shots server); nothing is saved.
    await nav("My goals"); await waitFor("Recommend goals");
    await click("✦ Recommend goals", "button"); await waitFor("Recommended changes", 30000);
    await shot("03_my_goals", "My goals (goal sheet): the AI's recommended goal types, goals, descriptions and weightage for the person's role; nothing is saved until Apply changes");
  });
  await safe("jira evidence", async () => {
    await nav("Jira evidence"); await sleep(2500);
    await shot("04_jira_evidence", "Jira evidence: issues the employee worked on, linked automatically to a goal (editable), contribution role and approval");
  });
  await safe("self-appraisal (agent)", async () => {
    await nav("Self-appraisal"); await waitFor("Your self-appraisal");
    // The first visit drafts automatically (the button is busy meanwhile); otherwise press Draft / Redraft with AI.
    await sleep(4000);
    const shown = await js("return document.body.innerText.includes('How the AI drafted this');");
    if (!shown) { await waitFor("with AI", 60000); await click("with AI", "button.ai"); }
    await waitFor("How the AI drafted this", 60000);
    await click("How the AI drafted this", "button");
    await shot("05_self_appraisal", "Self-appraisal: drafted by the agent (plan, read-only tool calls, draft only), each Jira issue described in 1-2 lines, every claim cited");
  });
  await safe("reminders", async () => {
    await nav("Reminders"); await waitFor("New reminder");
    await shot("13_employee_reminders", "Reminders: inbox with AI 'What to do first', sent list, new reminder form with AI draft, who to remind");
  });
  await safe("profile", async () => {
    await top(); await nav("Home"); await sleep(1200);
    await js("document.querySelector('[aria-label=\"Edit my profile\"]').click(); return true;"); await sleep(900);
    await shot("14_profile_request", "Profile: changes to name, title, location, phone or photo go to HR for approval (HR people's own changes apply directly)", { full: false });
  });

  // ---- Manager ----
  await signIn("manager.demo");
  await safe("team reviews", async () => {
    await waitFor("Team reviews"); await sleep(1500);
    await shot("15_manager_team_reviews", "Manager, Team reviews: reports' appraisals, AI review brief, feedback, clarification and submit");
    await click("Goals", "main button"); await sleep(1500);
    await shot("16_manager_report_goals", "Manager, report goals: progress against target, agree draft goals, modify weightage");
  });
  await safe("jira approvals", async () => {
    await nav("Jira approvals"); await sleep(2000);
    await shot("15b_manager_jira_approvals", "Manager, Jira approvals: approve each Jira issue a report linked to a goal, or ask for changes");
  });
  await safe("manager home", async () => {
    await nav("Home"); await waitFor("Goal progress"); await waitReopened();
    await shot("17_manager_home", "Manager Home: own goals, plus the reopened-Jira notice for a report's issue");
  });
  await safe("manager reminders", async () => {
    await nav("Reminders"); await waitFor("New reminder");
    await click("Suggest"); await sleep(1500);
    await js(`const sel = document.querySelectorAll('.rm-form select'); const pick = (s, text) => { const o = [...s.options].find(o => o.textContent.includes(text));
        const set = Object.getOwnPropertyDescriptor(HTMLSelectElement.prototype, 'value').set; set.call(s, o.value); s.dispatchEvent(new Event('change', { bubbles: true })); };
        pick(sel[0], 'Employee Demo'); await new Promise(r => setTimeout(r, 300)); pick(document.querySelectorAll('.rm-form select')[1], 'Start your self-appraisal'); return true;`);
    await click("Draft with AI"); await waitFor("Based on");
    await shot("18_manager_reminders", "Manager, Reminders: AI draft from pending facts (edited before sending) and AI 'Who to remind'");
  });

  // ---- HR ----
  await signIn("hr.demo");
  await safe("hr cycle dashboard", async () => {
    await nav("Cycle dashboard"); await waitFor("appraisal cycle");
    await shot("19_hr_cycle_dashboard", "HR, Cycle dashboard: self-appraisals submitted and manager reviews done for every team; click a team for its progress tree");
    await js("[...document.querySelectorAll('tr.teamrow')].find(r => r.textContent.startsWith('Development')).click(); return true;");
    await waitFor("workflow status only");
    await shot("19b_hr_team_progress", "HR, team progress tree: each person's goals, self-appraisal and review, and what is waiting on each manager");
  });
  await safe("hr organisation", async () => {
    await nav("Organisation"); await waitFor("people in");
    await shot("20_hr_organisation_web", "HR, Organisation (web view): reporting lines, cycle stage, search, add, move and remove people", { full: false });
    await click("Chart", "button"); await sleep(1500);
    await shot("21_hr_organisation_chart", "HR, Organisation (chart view): a top-down reporting tree with connector lines, one per person at the top");
    const csv = JSON.stringify(readFileSync(SAMPLE_CSV, "utf8").replace(/^\uFEFF/, ""));
    await top(); await click("Import CSV"); await sleep(600);
    await js(`const input = document.querySelector('.os-file input'); const dt = new DataTransfer();
        dt.items.add(new File([${csv}], 'organisation_import_sample.csv', { type: 'text/csv' })); input.files = dt.files;
        input.dispatchEvent(new Event('change', { bubbles: true })); return true;`);
    await waitFor("rows");
    await shot("22_hr_org_import_preview", "HR, Organisation import: preview of every change (manager moves, updates, new, returning, leavers) before applying", { full: false });
    await click("Close"); await sleep(400);
  });
  await safe("hr profile requests", async () => {
    await nav("Profile requests"); await sleep(1200);
    await shot("23_hr_profile_requests", "HR, Profile requests: approve, change or reject employees' profile changes");
  });
  await safe("hr documents", async () => {
    await nav("HR documents"); await sleep(1200);
    await shot("24_hr_documents", "HR, HR documents: cycle guide, goal-setting guidance, review checklist and more");
    await typeInto(".hd-bar input", "How much should each goal count?");
    await js("document.querySelector('.hd-bar').requestSubmit(); return true;"); await waitFor("Sources");
    await top();
    await shot("24b_hr_documents_search", "HR, HR documents search: an AI answer from the documents only, every part cited, the search guide's extra words, and the sources");
  });
  await safe("hr history", async () => {
    await nav("History"); await sleep(1500);
    await shot("25_hr_history", "HR, History: the audit trail of actions");
  });

  // ---- Executive ----
  await signIn("executive.demo");
  await safe("company view", async () => {
    await waitFor("Company"); await sleep(1500);
    await shot("26_exec_company_view", "Executive, Company view: company-level counts, cycle progress and teams; no employee is named or ranked");
    await js("document.querySelectorAll('.frow.flink')[1].click(); return true;"); await waitFor("Managers behind on");
    await shot("26b_exec_step_managers", "Executive, managers behind on a cycle step: managers only, with their reports' status");
    await js("[...document.querySelectorAll('tr.teamrow')].find(r => r.textContent.startsWith('Development')).click(); return true;"); await waitFor("· managers");
    await js("document.getElementById('step-managers')?.querySelector('button.linkbtn')?.click(); return true;"); await sleep(600);
    await shot("26c_exec_team_managers", "Executive, a team's managers as a tree, each with counts over their direct reports");
  });
  await safe("exec organisation", async () => {
    await top(); await nav("Organisation"); await waitFor("view only");
    await click("Chart", "button"); await sleep(1500);
    await shot("26d_exec_organisation", "Executive, Organisation (view only): structure only, no appraisal status, only HR can change it");
  });
  await safe("exec home", async () => {
    await top(); await nav("Home"); await sleep(1500);
    await shot("27_exec_home", "Executive Home: goals and the self-appraisal are optional for the Leadership team");
  });

  // ---- Phone (390 px wide): the sidebar becomes a top bar with a sideways-scrolling menu ----
  await viewport(390, 844, true);
  await open("/");
  await js("await fetch('/api/auth/logout', { method: 'POST', headers: { 'x-csrf-token': __csrf() } }); return true;");
  await open("/");
  await shot("28_mobile_sign_in", "Sign in on a phone", { full: false });
  await signIn("employee.demo");
  await safe("mobile home", async () => {
    await waitFor("Goal progress");
    await shot("29_mobile_home", "Employee Home on a phone: top bar, menu scrolls sideways, cards stack", { maxHeight: 3200 });
  });
  await signIn("hr.demo");
  await safe("mobile hr", async () => {
    await nav("Cycle dashboard"); await waitFor("appraisal cycle");
    await shot("31_mobile_hr_cycle", "HR Cycle dashboard on a phone", { full: false });
  });
  await viewport(1440, 900);

  writeFileSync(join(OUT, "index.json"), JSON.stringify(shots, null, 1));
  console.log(`\n${shots.length} screenshots in ${OUT}`);
}

try {
  await run();
} finally {
  try { ws?.close(); } catch { /* closing */ }
  browser.kill();
  await sleep(500);
  try { rmSync(profile, { recursive: true, force: true }); } catch { /* Chrome may still hold files; the OS temp cleanup removes them */ }
}
