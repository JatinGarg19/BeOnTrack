// Screenshots of every BeOnTrack screen, for the handbook and the blueprint mockups.
//
// Usage (with the backend on :8000 and the frontend on :5173 running, demo data loaded):
//   node scripts/mockups/shoot.mjs [output-folder]          default output: docs/screens
//
// Drives the Chrome (or Edge) installed on this computer through its built-in DevTools protocol: no packages to install.
// Chrome runs headless with a throwaway profile, so your own browser data is never touched.
// Creates a temporary learning goal for the Learning guide shots and removes it (and its plans, cards, quizzes and
// practice) at the end through the app's own API. Everything is synthetic demo data.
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

async function run() {
  await connect();
  await send("Page.enable");
  await send("Runtime.enable");
  await viewport(1440, 900);

  // ---- Sign-in ----
  await open("/");
  await js("await fetch('/api/auth/logout', { method: 'POST', headers: { 'x-csrf-token': __csrf() } }); return true;");
  await open("/");
  await shot("01_sign_in", "Sign in: four demo roles, no password in demo mode", { full: false });

  // ---- Employee ----
  await signIn("employee.demo");
  await waitFor("Goal progress"); await waitReopened();
  await shot("02_employee_home", "Employee Home: reopened-Jira notice, goal progress by type, Jira, review and appraisal tiles, Stay on track, this week's work and timeline");
  await nav("My goals"); await waitFor("Customer Success");
  await shot("03_my_goals", "My goals: goals grouped by type with points, progress against target and evidence");
  await nav("Jira evidence"); await sleep(2500);
  await shot("04_jira_evidence", "Jira evidence: issues the employee worked on, suggested goal, contribution role, link pane");
  // Self-appraisal: draft the missing Jira descriptions for the picture, then clear only the ones this script created.
  const undescribed = await js("return (await __api('GET', '/appraisals/work-items')).items.filter(i => !i.description && !i.flagged).map(i => i.link_id);");
  try {
    await nav("Self-appraisal"); await waitFor("Describe your work");
    if (undescribed.length) { await click("with AI", "button.ai"); await waitFor(" Jira issues described"); }
    await shot("05_self_appraisal", "Self-appraisal: 1 · describe each linked Jira issue in 1-2 lines (AI draft, your edits), 2 · draft the cited appraisal");
  } finally {
    await js(`for (const id of ${JSON.stringify(undescribed)}) await __api('PUT', '/appraisals/work-items/' + id, { description: '' }); return true;`).catch(() => undefined);
  }

  // Learning guide: a temporary learning goal, removed at the end
  const goal = await js(`return (await __api('POST', '/goals', { title: 'Learn to write automation scripts in Python', category: 'Own Goals', weight: 0 })).id;`);
  try {
    await nav("Learning guide"); await waitFor("Your goals");
    await click("Learn to write automation scripts in Python", "button.lg-goal");
    await click("Make a learning plan"); await waitFor("Week 1");
    await click("Sources:", "button");
    await shot("06_learning_plan", "Learning guide, Plan: weekly steps citing library sections; Sources panel shows what the search found and what was cited");
    await click("Study notes", "[role=tab]"); await click("Make study notes"); await waitFor("Worked example");
    await click("Sources:", "button");
    await shot("07_learning_study_notes", "Learning guide, Study notes: key points, worked example, common mistakes, self-check questions, each cited");
    await click("Flashcards", "[role=tab]"); await click("Make flashcards"); await waitFor("Click to show the answer");
    await js("document.querySelector('.lg-card').click(); return true;"); await sleep(500);
    await shot("08_learning_flashcards", "Learning guide, Flashcards: flip a card, then mark 'knew it' or 'review again'");
    await click("Review again"); await sleep(400);
    await click("Quiz", "[role=tab]"); await click("Quiz me"); await waitFor("Check my answers");
    await js("document.querySelectorAll('.lg-q').forEach((f, i) => { const r = f.querySelectorAll('input'); r[(i + 1) % r.length].click(); }); return true;");
    await click("Check my answers"); await waitFor("correct");
    await shot("09_learning_quiz", "Learning guide, Quiz: questions from the library, marked by the app (not the AI), each answer with its source");
    await click("Practice", "[role=tab]"); await click("Give me a practice task"); await waitFor("Your attempt");
    await js(`const t = document.querySelector('.lg-attempt'); const set = Object.getOwnPropertyDescriptor(HTMLTextAreaElement.prototype, 'value').set;
      set.call(t, 'I wrote rename.py with argparse (--input, --dry-run), logging at INFO and a main() guard. It skips files already renamed, so it is safe to run twice.');
      t.dispatchEvent(new Event('input', { bubbles: true })); return true;`);
    await click("Get feedback"); await waitFor("Learning feedback only");
    await shot("10_learning_practice", "Learning guide, Practice: hands-on task and AI learning feedback per criterion (no score); attempts with secrets are refused");
    await click("Weak areas", "[role=tab]"); await waitFor("Next steps");
    await shot("11_learning_weak_areas", "Learning guide, Weak areas: sections missed in quizzes or marked 'review again', with AI next steps");
    await js(`const t = document.querySelector('.lg-ask textarea'); const set = Object.getOwnPropertyDescriptor(HTMLTextAreaElement.prototype, 'value').set;
      set.call(t, 'What should I do about exceptions?'); t.dispatchEvent(new Event('input', { bubbles: true })); return true;`);
    await click("Ask", ".lg-ask button"); await sleep(1500);
    await js("const b = [...document.querySelectorAll('.lg-ask button')].find(e => e.textContent.includes('Sources:')); b && b.click(); return true;");
    await shot("12_learning_ask_sources", "Learning guide, Ask the guide: answer from the library; smarter search added AI keywords; Sources panel with match scores");
  } finally {
    await js(`await __api('DELETE', '/goals/${goal}'); return true;`).catch(() => undefined);
  }
  await nav("Reminders"); await waitFor("New reminder");
  await shot("13_employee_reminders", "Reminders: inbox with AI 'What to do first', sent list, new reminder form with AI draft, who to remind");
  await top(); await nav("Home"); await sleep(1200);
  await js("document.querySelector('[aria-label=\"Edit my profile\"]').click(); return true;"); await sleep(900);
  await shot("14_profile_request", "Profile: changes to name, title, location, phone or photo go to HR for approval", { full: false });

  // ---- Manager ----
  await signIn("manager.demo");
  await waitFor("Team reviews"); await sleep(1500);
  await shot("15_manager_team_reviews", "Manager, Team reviews: reports' appraisals, AI review brief, feedback, clarification and submit");
  await click("Goals", "main button"); await sleep(1500);
  await shot("16_manager_report_goals", "Manager, report goals: progress against target, agree draft goals, set or change targets");
  await nav("Home"); await waitFor("Goal progress"); await waitReopened();
  await shot("17_manager_home", "Manager Home: own goals, plus the reopened-Jira notice for a report's issue");
  await nav("Reminders"); await waitFor("New reminder");
  await click("Suggest"); await sleep(1500);
  await js(`const sel = document.querySelectorAll('.rm-form select'); const pick = (s, text) => { const o = [...s.options].find(o => o.textContent.includes(text));
      const set = Object.getOwnPropertyDescriptor(HTMLSelectElement.prototype, 'value').set; set.call(s, o.value); s.dispatchEvent(new Event('change', { bubbles: true })); };
      pick(sel[0], 'Employee Demo'); await new Promise(r => setTimeout(r, 300)); pick(document.querySelectorAll('.rm-form select')[1], 'Start your self-appraisal'); return true;`);
  await click("Draft with AI"); await waitFor("Based on");
  await shot("18_manager_reminders", "Manager, Reminders: AI draft from pending facts (edited before sending) and AI 'Who to remind'");

  // ---- HR ----
  await signIn("hr.demo");
  await waitFor("appraisal cycle");
  await shot("19_hr_cycle_dashboard", "HR, Cycle dashboard: workflow counts by team; teams under 5 people hidden");
  await nav("Organisation"); await waitFor("people in");
  await shot("20_hr_organisation_web", "HR, Organisation (web view): reporting lines, cycle stage, add, move and remove people", { full: false });
  await click("Chart", "button"); await sleep(1200);
  await shot("21_hr_organisation_chart", "HR, Organisation (chart view): departments, heads and teams");
  const csv = JSON.stringify(readFileSync(SAMPLE_CSV, "utf8").replace(/^\uFEFF/, ""));
  await click("Import CSV"); await sleep(600);
  await js(`const input = document.querySelector('.os-file input'); const dt = new DataTransfer();
      dt.items.add(new File([${csv}], 'organisation_import_sample.csv', { type: 'text/csv' })); input.files = dt.files;
      input.dispatchEvent(new Event('change', { bubbles: true })); return true;`);
  await waitFor("rows");
  await shot("22_hr_org_import_preview", "HR, Organisation import: preview of every change (manager moves, updates, new, returning, leavers) before applying", { full: false });
  await click("Close"); await sleep(400);
  await nav("Profile requests"); await sleep(1200);
  await shot("23_hr_profile_requests", "HR, Profile requests: approve, change or reject employees' profile changes");
  await nav("HR documents"); await sleep(1200);
  await shot("24_hr_documents", "HR, HR documents: cycle guide, goal-setting guidance, review checklist and more");
  await nav("History"); await sleep(1500);
  await shot("25_hr_history", "HR, History: the audit trail of actions");

  // ---- Executive ----
  await signIn("executive.demo");
  await waitFor("Company"); await sleep(1500);
  await shot("26_exec_company_view", "Executive, Company view: company-level aggregates only; no individual is ranked");
  await nav("Home"); await sleep(1500);
  await shot("27_exec_home", "Executive Home: goals and the self-appraisal are optional for the Leadership team");

  // ---- Phone (390 px wide): the sidebar becomes a top bar with a sideways-scrolling menu ----
  await viewport(390, 844, true);
  await open("/");
  await js("await fetch('/api/auth/logout', { method: 'POST', headers: { 'x-csrf-token': __csrf() } }); return true;");
  await open("/");
  await shot("28_mobile_sign_in", "Sign in on a phone", { full: false });
  await signIn("employee.demo");
  await waitFor("Goal progress");
  await shot("29_mobile_home", "Employee Home on a phone: top bar, menu scrolls sideways, cards stack", { maxHeight: 3200 });
  await nav("Learning guide"); await waitFor("Your goals");
  await shot("30_mobile_learning", "Learning guide on a phone", { full: false });
  await signIn("hr.demo");
  await waitFor("appraisal cycle");
  await shot("31_mobile_hr_cycle", "HR Cycle dashboard on a phone", { full: false });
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
