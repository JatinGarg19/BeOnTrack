// Reminders between people: inbox, sent list, and a form with AI help (draft, whom to remind, what to do first).
import { useEffect, useState } from "react";
import { api } from "./api";
import { PageHead, stamp, useLoad } from "./ui";

type Person = { id: number; name: string; title: string | null; photo: string | null };
type Rem = { id: number; topic: string; topic_label: string; message: string; drafted_by_ai: boolean; email_status: string; created_at: string;
  status: "unread" | "read" | "done" | "dismissed"; from: Person; to: Person; direction: "received" | "sent";
  appraisals?: { user_id: number; name: string; appraisal_id: number }[] };
type Box = { received: Rem[]; sent: Rem[]; unread: number; email: string };
type Recipient = { id: number; name: string; title: string | null; relation: string; topics: string[]; is_manager: boolean };
type Recipients = { recipients: Recipient[]; topics: Record<string, string> };
type Suggestion = { recipient_id: number; name: string; topic: string; topic_label: string; reason: string; facts: string[] };
type Summary = { items: { reminder_ids: number[]; action: string }[]; source: "ai" | "rules"; open?: number; note: string | null };

function Initials({ p }: { p: Person }) {
  return p.photo ? <img className="rm-av" src={p.photo} alt="" /> : <span className="rm-av ini">{p.name.split(" ").map((w) => w[0]).join("").slice(0, 2)}</span>;
}

function SourceTag({ source }: { source: string }) {
  return source === "ai" ? <span className="rm-tag ai">✦ AI</span> : <span className="rm-tag rules" title="The AI was unavailable, so fixed rules were used">Fixed rules</span>;
}

export function Reminders({ onUnread, go }: { onUnread: (n: number) => void; go?: (tab: string, opts?: { appraisal?: number }) => void }) {
  const box = useLoad<Box>("/reminders");
  const rec = useLoad<Recipients>("/reminders/recipients");
  const [summary, setSummary] = useState<Summary | null>(null);
  const [sugg, setSugg] = useState<{ suggestions: Suggestion[]; source: string; note: string | null; considered?: number } | null>(null);
  const [suggBusy, setSuggBusy] = useState(false);
  const [to, setTo] = useState<number | "">("");
  const [topic, setTopic] = useState("");
  const [message, setMessage] = useState("");
  const [drafted, setDrafted] = useState<{ source: string; facts: string[] } | null>(null);
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState<{ ok: boolean; text: string } | null>(null);
  const [tab, setTab] = useState<"inbox" | "sent">("inbox");

  useEffect(() => { if (box.data) onUnread(box.data.unread); }, [box.data?.unread]);
  useEffect(() => { api.get<Summary>("/reminders/summary").then(setSummary).catch(() => setSummary(null)); }, [box.data?.received.length]);

  const recipient = rec.data?.recipients.find((r) => r.id === to);
  const act = async (r: Rem, action: string) => {
    await api.post(`/reminders/${r.id}/status`, { action });
    box.reload();
    api.get<Summary>("/reminders/summary").then(setSummary).catch(() => undefined);
  };
  const draft = async (rid = to, tp = topic) => {
    if (!rid || !tp) return;
    setBusy(true); setMsg(null);
    try {
      const d = await api.post<{ message: string; source: string; facts: string[] }>("/reminders/draft", { recipient_id: rid, topic: tp });
      setMessage(d.message); setDrafted({ source: d.source, facts: d.facts });
    } catch (e) { setMsg({ ok: false, text: (e as Error).message }); }
    setBusy(false);
  };
  const send = async () => {
    if (!to || !topic || !message.trim()) return;
    setBusy(true);
    try {
      await api.post("/reminders", { recipient_id: to, topic, message, drafted_by_ai: drafted?.source === "ai" });
      setMsg({ ok: true, text: `Sent to ${recipient?.name}. They see it in their Reminders (email is off).` });
      setMessage(""); setDrafted(null); setTopic(""); box.reload();
      if (sugg) setSugg({ ...sugg, suggestions: sugg.suggestions.filter((s) => !(s.recipient_id === to && s.topic === topic)) });
    } catch (e) { setMsg({ ok: false, text: (e as Error).message }); }
    setBusy(false);
  };
  const loadSuggestions = async () => {
    setSuggBusy(true);
    try { setSugg(await api.get("/reminders/suggestions")); } catch (e) { setMsg({ ok: false, text: (e as Error).message }); }
    setSuggBusy(false);
  };
  const useSuggestion = (s: Suggestion) => { setTo(s.recipient_id); setTopic(s.topic); setMessage(""); setDrafted(null); draft(s.recipient_id, s.topic); };

  if (box.error) return <p className="error">{box.error}</p>;
  if (!box.data || !rec.data) return null;
  const received = box.data.received;
  const open = received.filter((r) => r.status !== "done");
  const byId = Object.fromEntries(received.map((r) => [r.id, r]));
  return (
    <>
      <PageHead title="Reminders" sub={<>Ask a colleague to review or update goals, links and appraisals. In-app only · email is off for now.</>}
        right={<span className="pill">{box.data.unread} unread</span>} />
      <div className="grid two">
        <div>
          {summary && summary.items.length > 0 && (
            <section className="card rm-first">
              <div className="row"><h2>✦ What to do first</h2><SourceTag source={summary.source} /></div>
              <ol>
                {summary.items.map((it, i) => (
                  <li key={i}>{it.action} <span className="muted small">({it.reminder_ids.map((id) => byId[id]?.from.name).filter(Boolean).join(", ")})</span></li>
                ))}
              </ol>
            </section>
          )}
          <section className="card">
            <div className="seg rm-seg">
              <button className={tab === "inbox" ? "on" : ""} onClick={() => setTab("inbox")}>Inbox ({open.length})</button>
              <button className={tab === "sent" ? "on" : ""} onClick={() => setTab("sent")}>Sent ({box.data.sent.length})</button>
            </div>
            {(tab === "inbox" ? received : box.data.sent).map((r) => {
              const who = tab === "inbox" ? r.from : r.to;
              return (
                <div key={r.id} className={`rm-item ${r.status}`} onClick={() => tab === "inbox" && r.status === "unread" && act(r, "read")}>
                  <Initials p={who} />
                  <div className="rm-body">
                    <div className="row"><b>{tab === "inbox" ? who.name : `To ${who.name}`}</b><span className="rm-topic">{r.topic_label}</span>
                      {r.drafted_by_ai && <span className="rm-tag ai" title="Drafted with AI, edited and sent by a person">✦ drafted</span>}
                      <span className="muted small right">{stamp(r.created_at)}</span></div>
                    <p>{r.message}</p>
                    <div className="row">
                      <span className={`rm-status ${r.status}`}>{r.status === "unread" ? "New" : r.status === "read" ? "Seen" : r.status === "done" ? "Done" : "Dismissed"}</span>
                      {tab === "inbox" && go && r.appraisals?.map((a) => (
                        <button key={a.appraisal_id} className="primary small" onClick={(e) => { e.stopPropagation(); if (r.status === "unread") act(r, "read"); go("review", { appraisal: a.appraisal_id }); }}>
                          View {a.name.split(" ")[0]}'s appraisal</button>))}
                      {tab === "inbox" && r.status !== "done" && <button className="linkbtn small" onClick={(e) => { e.stopPropagation(); act(r, "done"); }}>Mark done</button>}
                      {tab === "inbox" && r.status === "done" && <button className="linkbtn small" onClick={(e) => { e.stopPropagation(); act(r, "reopen"); }}>Reopen</button>}
                      {tab === "inbox" && <button className="linkbtn small" onClick={(e) => { e.stopPropagation(); act(r, "dismiss"); }}>Dismiss</button>}
                    </div>
                  </div>
                </div>
              );
            })}
            {(tab === "inbox" ? received : box.data.sent).length === 0 && <p className="muted">{tab === "inbox" ? "No reminders for you." : "You have not sent any reminders."}</p>}
          </section>
        </div>
        <div>
          <section className="card rm-form">
            <h2>New reminder</h2>
            <label>To
              <select value={to} onChange={(e) => { setTo(e.target.value ? Number(e.target.value) : ""); setTopic(""); setDrafted(null); }}>
                <option value="">Choose a person…</option>
                {["Your manager", "Your reportee", "Via HR"].map((group) => {
                  const people = rec.data!.recipients.filter((r) => r.relation === group);
                  return people.length ? <optgroup key={group} label={group}>{people.map((r) => <option key={r.id} value={r.id}>{r.name}{r.title ? ` · ${r.title}` : ""}</option>)}</optgroup> : null;
                })}
              </select>
            </label>
            <label>About
              <select value={topic} onChange={(e) => { setTopic(e.target.value); setDrafted(null); }} disabled={!recipient}>
                <option value="">Choose a topic…</option>
                {recipient?.topics.map((t) => <option key={t} value={t}>{rec.data!.topics[t]}</option>)}
              </select>
            </label>
            <div className="row"><b className="small">Message</b>
              <button className="right" onClick={() => draft()} disabled={busy || !to || !topic}>{busy ? "Drafting…" : "✦ Draft with AI"}</button></div>
            <textarea value={message} onChange={(e) => setMessage(e.target.value)} rows={5} maxLength={600}
              placeholder="Write a short, friendly reminder, or let the AI draft one from what is pending." />
            {drafted && (
              <p className="muted small"><SourceTag source={drafted.source} /> Based on: {drafted.facts.join("; ")}. Edit it before sending.</p>
            )}
            <div className="row"><button className="primary" onClick={send} disabled={busy || !to || !topic || !message.trim()}>Send reminder</button>
              <span className="muted small">{message.length}/600 · one per person and topic a day</span></div>
            {msg && <p className={msg.ok ? "okbox" : "error"}>{msg.text}</p>}
          </section>
          <section className="card">
            <div className="row"><h2>✦ Who to remind</h2>
              <button className="right" onClick={loadSuggestions} disabled={suggBusy}>{suggBusy ? "Checking…" : sugg ? "Refresh" : "Suggest"}</button></div>
            <p className="muted small">Checks pending goals, links and appraisals for the people you can remind, and suggests who to remind first.</p>
            {sugg && <p className="muted small"><SourceTag source={sugg.source} />{sugg.considered ? ` ${sugg.considered} pending item${sugg.considered === 1 ? "" : "s"} found.` : ""}</p>}
            {sugg?.note && <p className="muted">{sugg.note}</p>}
            {sugg?.suggestions.map((s) => (
              <div key={`${s.recipient_id}-${s.topic}`} className="rm-sugg">
                <div><b>{s.name}</b> · <span className="rm-topic">{s.topic_label}</span><p className="small">{s.reason}</p></div>
                <button className="linkbtn" onClick={() => useSuggestion(s)}>Use</button>
              </div>
            ))}
          </section>
        </div>
      </div>
    </>
  );
}
