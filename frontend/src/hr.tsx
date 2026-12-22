// HR screens: the organisation chart (web and column views, add and remove people, logged employee records)
// and the HR document library.
import { createContext, useContext, useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import { api, type HrDoc, type HrDocAsk, type HrRecord, type Org, type OrgPerson } from "./api";
import { OrgSyncButtons } from "./orgsync";
import { PageHead, day, fullDay, label, statusChip, useLoad } from "./ui";

/** HR actions shared by both org views and the profile panel. */
type Actions = { add: (manager: OrgPerson) => void; remove: (p: OrgPerson) => void; record: (p: OrgPerson) => void; rootIds: number[] };
const ActionsCtx = createContext<Actions | null>(null);

function PersonActions({ p, compact }: { p: OrgPerson; compact?: boolean }) {
  const a = useContext(ActionsCtx);
  if (!a) return null;
  const stop = (fn: () => void) => (e: React.MouseEvent) => { e.stopPropagation(); fn(); };
  return (
    <span className={`pacts ${compact ? "compact" : ""}`}>
      <button className="pact add" title={`Add a reportee to ${p.name}`} aria-label={`Add a reportee to ${p.name}`} onClick={stop(() => a.add(p))}>+</button>
      {!a.rootIds.includes(p.id) && (
        <button className="pact remove" title={`Remove ${p.name}`} aria-label={`Remove ${p.name}`} onClick={stop(() => a.remove(p))}>−</button>
      )}
    </span>
  );
}

const DEPT_COLOR: Record<string, string> = {
  Leadership: "#0a2350", Development: "#257de0", "CS/PS": "#00a888", IT: "#6a4ce2", HR: "#d0730f", "Sales & Marketing": "#e24d8b",
  QA: "#8a5cf6", DevOps: "#0e9fb3", Database: "#b0832a",
};
const STAGE: Record<string, { text: string; cls: string }> = {
  not_started: { text: "Not started", cls: "grey" }, draft: { text: "Draft", cls: "grey" }, submitted: { text: "Submitted", cls: "info" },
  in_review: { text: "In review", cls: "info" }, reviewed: { text: "Reviewed", cls: "ok" }, acknowledged: { text: "Acknowledged", cls: "ok" },
  not_shown: { text: "Not shown to HR", cls: "grey" },  // Leadership team: profile only
};
const initials = (n: string) => n.split(" ").map((w) => w[0]).join("").slice(0, 2).toUpperCase();
const isFiller = (p: OrgPerson) => /\d$/.test(p.name);  // numbered sample people ("Development Demo 7")

function Person({ p, onOpen, lead, hit }: { p: OrgPerson; onOpen: (p: OrgPerson) => void; lead?: boolean; hit?: boolean }) {
  const s = STAGE[p.stage] ?? STAGE.not_started;
  return (
    <div role="button" tabIndex={0} className={`orgp ${lead ? "lead" : ""} ${hit ? "hit" : ""}`} onClick={() => onOpen(p)}
      onKeyDown={(e) => e.key === "Enter" && onOpen(p)} title={`${p.name} · ${p.title ?? ""}`}>
      <span className="oav" style={{ background: DEPT_COLOR[p.department] ?? "#5b6b7c" }}>{p.photo ? <img src={p.photo} alt="" /> : initials(p.name)}</span>
      <span className="grow"><b>{p.name}</b><small>{p.title}</small></span>
      {p.direct_reports > 0 && <span className="orep" title={`${p.direct_reports} reportees`}>{p.direct_reports}</span>}
      {p.stage !== "hidden" && <i className={`ostage ${s.cls}`} title={`Self-appraisal: ${s.text}`} />}
      <PersonActions p={p} compact />
    </div>
  );
}

export function OrgChart() {
  const d = useLoad<Org>("/hr/org");
  const [open, setOpen] = useState<OrgPerson | null>(null);
  const [filter, setFilter] = useState("All");
  const [q, setQ] = useState("");
  const [expanded, setExpanded] = useState<Record<string, boolean>>({});
  const [view, setView] = useState<"web" | "chart">("web");
  const [selected, setSelected] = useState<number | null>(null);
  const [dialog, setDialog] = useState<{ kind: "add" | "remove" | "record"; p: OrgPerson } | null>(null);
  const [flash, setFlash] = useState<string | null>(null);
  const byId = useMemo(() => new Map((d.data?.people ?? []).map((p) => [p.id, p])), [d.data]);
  const actions = useMemo<Actions | null>(() => d.data && !d.data.read_only ? {
    add: (m) => setDialog({ kind: "add", p: m }), remove: (p) => setDialog({ kind: "remove", p }),
    record: (p) => setDialog({ kind: "record", p }), rootIds: d.data.root_ids ?? [d.data.root_id],
  } : null, [d.data]);
  // Each new search starts fresh: the first person it finds becomes the selection (so the Web view lights their line and the
  // side panel shows them, instead of keeping an earlier selection), and the view scrolls to them. Clearing the search clears it.
  useEffect(() => {
    const text = q.trim().toLowerCase();
    const first = text ? (d.data?.people ?? []).find((p) => p.name.toLowerCase().includes(text) || (p.title ?? "").toLowerCase().includes(text)) : undefined;
    setSelected(first ? first.id : null);
    if (!first) return;
    const t = setTimeout(() => {
      const el = (document.querySelector(".otree .orgp.hit") ?? document.querySelector(".orgweb g.webnode.hit")) as HTMLElement | null;
      if (!el) return;
      // The Chart view scrolls sideways inside its own box: centre the match there first (directly, because a smooth
      // scrollIntoView does not reliably move both that box and the page), then bring it into view on the page.
      const box = el.closest(".otree-scroll") as HTMLElement | null;
      if (box) {
        const r = el.getBoundingClientRect(), b = box.getBoundingClientRect();
        box.scrollLeft += r.left - b.left - (b.width - r.width) / 2;
      }
      el.scrollIntoView({ block: "center", inline: "nearest", behavior: "smooth" });
    }, 150);
    return () => clearTimeout(t);
  }, [q, view]);  // eslint-disable-line react-hooks/exhaustive-deps
  if (d.error) return <p className="error">{d.error}</p>;
  if (!d.data) return <div className="card skeleton" style={{ height: 400 }} />;
  const org = d.data;
  const changed = (text: string) => { setFlash(text); setDialog(null); setOpen(null); d.reload(); };
  // Everyone with no manager heads their own chart (the main one first); both views draw each chart separately.
  const roots = (org.root_ids ?? [org.root_id]).map((id) => byId.get(id)!).filter(Boolean);
  const kidsOf = new Map<number, OrgPerson[]>();
  org.people.forEach((p) => p.manager_id && kidsOf.set(p.manager_id, [...(kidsOf.get(p.manager_id) ?? []), p]));
  const query = q.trim().toLowerCase();
  const match = (p: OrgPerson) => !!query && (p.name.toLowerCase().includes(query) || (p.title ?? "").toLowerCase().includes(query));
  // A branch with a search match below it is always open, so the match can be seen.
  const hitBelow = (p: OrgPerson): boolean => (kidsOf.get(p.id) ?? []).some((k) => match(k) || hitBelow(k));
  // A manager's branch can be closed; branches of more than 8 people (numbered sample people) start closed.
  const closed = (p: OrgPerson) => (query && hitBelow(p)) ? false
    : expanded[`n${p.id}`] === undefined ? (kidsOf.get(p.id)?.length ?? 0) > 8 : !expanded[`n${p.id}`];
  const toggle = (p: OrgPerson) => setExpanded({ ...expanded, [`n${p.id}`]: closed(p) });
  const total = org.people.length;
  const subLine = <p className="muted small orgsub">{total} people in {org.departments.length} departments · {org.cycle.replace("-", " ")} · {org.read_only ? "view only: HR maintains the organisation" : "hover a person for + and −"}</p>;

  return (
    <ActionsCtx.Provider value={actions}>
      <PageHead title="Organisation"
        right={org.read_only ? undefined : <OrgSyncButtons onApplied={(t) => { setFlash(t); d.reload(); }} />} />
      {flash && <p className="okbox orgflash" role="status">{flash} <button className="linkbtn small" onClick={() => setFlash(null)}>Dismiss</button></p>}
      <div className="orgbar">
        <div className="chips">
          {["All", ...org.departments.filter((x) => x.name !== "Leadership").map((x) => x.name)].map((n) => (
            <button key={n} className={`rolechip ${filter === n ? "on" : ""}`} onClick={() => setFilter(n)}>
              {n !== "All" && <i className="dot" style={{ background: DEPT_COLOR[n] }} />}{n}
              {n !== "All" && <small> {org.departments.find((x) => x.name === n)?.people}</small>}
            </button>
          ))}
        </div>
        <div className="row">
          <div className="seg" role="tablist" aria-label="Organisation view">
            <button role="tab" aria-selected={view === "web"} className={view === "web" ? "on" : ""} onClick={() => setView("web")}>◎ Web</button>
            <button role="tab" aria-selected={view === "chart"} className={view === "chart" ? "on" : ""} onClick={() => setView("chart")}>▥ Chart</button>
          </div>
          <input className="orgsearch" type="search" placeholder="Find a person or job title" value={q} onChange={(e) => setQ(e.target.value)}
            aria-label="Find a person or job title" />
          {query && (() => { const n = org.people.filter(match).length; return <span className={`small ${n ? "muted" : "warn orgfound"}`}>{n ? `${n} found` : "No one found"}</span>; })()}
        </div>
      </div>

      {view === "web" && roots.map((r, i) => (
        <div key={r.id}>
          {roots.length > 1 && <h2 className="orgchartname">{i === 0 ? "Main organisation" : `${r.name}'s organisation`} <small className="muted">{r.title}</small></h2>}
          {i === 0 && subLine}
          <OrgWeb org={org} byId={byId} rootId={r.id} onOpen={setOpen} filter={filter} match={match} hasQuery={!!query}
            selected={selected} onSelect={setSelected} />
        </div>
      ))}
      {view === "chart" && (<>
        {roots.map((r, i) => (
          <section key={r.id} className="card ochart">
            {roots.length > 1 && <h2 className="orgchartname">{i === 0 ? "Main organisation" : `${r.name}'s organisation`} <small className="muted">{r.title}</small></h2>}
            {i === 0 && subLine}
            <div className="otree-scroll" ref={(el) => { if (el && !el.dataset.centred) { el.dataset.centred = "1"; el.scrollLeft = (el.scrollWidth - el.clientWidth) / 2; } }}>
              <ul className="otree">
                <OrgBranch p={r} kidsOf={kidsOf} onOpen={setOpen} match={match} filter={filter} closed={closed} toggle={toggle} />
              </ul>
            </div>
          </section>
        ))}
      <div className="orglegend muted small">
        {!org.read_only && <>Self-appraisal stage: <i className="ostage grey" /> not started or draft <i className="ostage info" /> submitted or in review <i className="ostage ok" /> reviewed or acknowledged </>}
        <span className="orep">n</span> reportees · {org.note}
      </div>
      </>)}

      {open && <Profile p={open} byId={byId} onClose={() => setOpen(null)} onOpen={setOpen} />}
      {dialog?.kind === "add" && <AddPerson manager={dialog.p} departments={org.departments.map((x) => x.name)} byId={byId}
        onClose={() => setDialog(null)} onDone={changed} />}
      {dialog?.kind === "remove" && <RemovePerson p={dialog.p} byId={byId} onClose={() => setDialog(null)}
        onDone={(text) => { if (selected === dialog.p.id) setSelected(null); changed(text); }} />}
      {dialog?.kind === "record" && <RecordPanel p={dialog.p} onClose={() => setDialog(null)} />}
    </ActionsCtx.Provider>
  );
}

// ---------------------------------------------------------------- chart view: a top-down reporting tree

/** One person and, below them, everyone who reports to them, joined by connector lines. Reporting lines cross departments
 *  (a Development manager can run the DevOps team), so the tree follows managers, not departments. */
function OrgBranch({ p, kidsOf, onOpen, match, filter, closed, toggle }: {
  p: OrgPerson; kidsOf: Map<number, OrgPerson[]>; onOpen: (p: OrgPerson) => void; match: (p: OrgPerson) => boolean; filter: string;
  closed: (p: OrgPerson) => boolean; toggle: (p: OrgPerson) => void;
}) {
  const kids = [...(kidsOf.get(p.id) ?? [])].sort((a, b) => b.direct_reports - a.direct_reports || Number(isFiller(a)) - Number(isFiller(b)) || a.name.localeCompare(b.name));
  const shut = closed(p);
  const dim = filter !== "All" && p.department !== filter;
  return (
    <li>
      <div className={`onode ${dim ? "dim" : ""}`} style={{ borderTopColor: DEPT_COLOR[p.department] ?? "#5b6b7c" }}>
        <Person p={p} onOpen={onOpen} hit={match(p)} />
        <span className="odept">{p.department}{p.team && p.team !== p.department ? ` · ${p.team}` : ""}</span>
      </div>
      {kids.length > 0 && (
        <button className="otoggle" onClick={() => toggle(p)} aria-expanded={!shut}
          aria-label={`${shut ? "Show" : "Hide"} ${p.name}'s ${kids.length} reportees`}>{shut ? `▸ ${kids.length}` : "▾"}</button>
      )}
      {kids.length > 0 && !shut && (kids.every((k) => !kidsOf.get(k.id)?.length)
        // Nobody below manages anyone: stack them in one column under the manager, so the chart stays narrow.
        ? <ul className="ostack">{kids.map((k) => (
            <li key={k.id}><div className={`onode ${filter !== "All" && k.department !== filter ? "dim" : ""}`} style={{ borderTopColor: DEPT_COLOR[k.department] ?? "#5b6b7c" }}>
              <Person p={k} onOpen={onOpen} hit={match(k)} />
              <span className="odept">{k.department}{k.team && k.team !== k.department ? ` · ${k.team}` : ""}</span>
            </div></li>))}</ul>
        : <ul>{kids.map((k) => <OrgBranch key={k.id} p={k} kidsOf={kidsOf} onOpen={onOpen} match={match} filter={filter} closed={closed} toggle={toggle} />)}</ul>
      )}
    </li>
  );
}

// ---------------------------------------------------------------- web view

const SIZE = 1120, C = SIZE / 2;
const RADII = [0, 150, 265, 365, 445];  // ring per management level, for charts up to 5 levels deep
const OUTER = RADII[RADII.length - 1];
/** One ring per level. Deeper charts (someone added below the 5th level) get evenly spaced rings inside the same outer edge,
 *  so a new level never lands on its manager's ring, however deep the chart grows. */
const ringsFor = (maxDepth: number): number[] =>
  maxDepth <= RADII.length - 1 ? RADII : Array.from({ length: maxDepth + 1 }, (_, i) => (OUTER * i) / maxDepth);
type Node = { p: OrgPerson; depth: number; angle: number; x: number; y: number; kids: Node[] };

const polar = (r: number, a: number) => [C + r * Math.cos(a), C + r * Math.sin(a)] as const;

/** Radial tree: every subtree gets a slice of the circle in proportion to its headcount; each person sits on their level's ring. */
function layout(org: Org, byId: Map<number, OrgPerson>, rootId: number): { nodes: Node[]; rings: number[] } {
  const kids = new Map<number, OrgPerson[]>();
  org.people.forEach((p) => p.manager_id && kids.set(p.manager_id, [...(kids.get(p.manager_id) ?? []), p]));
  const deptOrder = org.departments.map((d) => d.name);
  const sortKids = (a: OrgPerson, b: OrgPerson) =>
    deptOrder.indexOf(a.department) - deptOrder.indexOf(b.department) || b.direct_reports - a.direct_reports || Number(isFiller(a)) - Number(isFiller(b));
  const weight = new Map<number, number>();
  const w = (id: number): number => {
    const ch = kids.get(id) ?? [];
    const v = ch.length ? ch.reduce((s, c) => s + w(c.id), 0) : 1;
    weight.set(id, v);
    return v;
  };
  w(rootId);
  const deepest = (id: number): number => Math.max(0, ...(kids.get(id) ?? []).map((c) => 1 + deepest(c.id)));
  const rings = ringsFor(deepest(rootId));
  const nodes: Node[] = [];
  const place = (p: OrgPerson, depth: number, a0: number, a1: number): Node => {
    const angle = depth === 0 ? -Math.PI / 2 : (a0 + a1) / 2;
    const [x, y] = polar(rings[depth], angle);
    const node: Node = { p, depth, angle, x, y, kids: [] };
    nodes.push(node);
    let a = a0;
    const ch = (kids.get(p.id) ?? []).sort(sortKids);
    const total = ch.reduce((s, c) => s + weight.get(c.id)!, 0);
    ch.forEach((c) => {
      const span = ((a1 - a0) * weight.get(c.id)!) / total;
      node.kids.push(place(c, depth + 1, a, a + span));
      a += span;
    });
    return node;
  };
  place(byId.get(rootId)!, 0, -Math.PI / 2, (3 * Math.PI) / 2);
  return { nodes, rings };
}

function OrgWeb({ org, byId, rootId, onOpen, filter, match, hasQuery, selected, onSelect }: {
  org: Org; byId: Map<number, OrgPerson>; rootId: number; onOpen: (p: OrgPerson) => void; filter: string; match: (p: OrgPerson) => boolean; hasQuery: boolean;
  selected: number | null; onSelect: (id: number | null) => void;
}) {
  const { nodes, rings } = useMemo(() => layout(org, byId, rootId), [org, byId, rootId]);
  // A shallow chart (for example Kaval's) only needs the inner rings, so its picture is cropped and drawn smaller.
  const outer = rings[rings.length - 1];
  const half = outer >= OUTER ? C : outer + 120;
  const at = useMemo(() => new Map(nodes.map((n) => [n.p.id, n])), [nodes]);
  const [hover, setHover] = useState<number | null>(null);
  const actions = useContext(ActionsCtx);
  const focus = hover ?? selected;

  // Hover (or the selected person) lights the reporting line up to the top and the person's reportees.
  const lit = useMemo(() => {
    if (focus == null || !at.has(focus)) return null;
    const s = new Set<number>([focus]);
    let m = byId.get(focus)?.manager_id;
    while (m) { s.add(m); m = byId.get(m)?.manager_id ?? null; }
    at.get(focus)?.kids.forEach((k) => s.add(k.p.id));
    return s;
  }, [focus, at, byId]);
  const active = (p: OrgPerson) => (lit ? lit.has(p.id) : (filter === "All" || p.department === filter || p.department === "Leadership") && (!hasQuery || match(p)));
  const radius = (n: Node) => (n.depth === 0 ? 26 : n.depth === 1 ? 19 : isFiller(n.p) ? 5 : n.p.direct_reports ? 16 : 12);
  const pinned = selected != null ? at.get(selected) : null;
  const shown = pinned ?? (hover != null ? at.get(hover) : null);
  const tipNode = hover != null ? at.get(hover) : null;
  const btnNodes = [...new Set([selected, hover])].filter((x): x is number => x != null).map((x) => at.get(x)).filter((x): x is Node => !!x);

  const link = (parent: Node, child: Node) => {
    const mid = (rings[parent.depth] + rings[child.depth]) / 2;
    const [x1, y1] = polar(mid, parent.depth === 0 ? child.angle : parent.angle);
    const [x2, y2] = polar(mid, child.angle);
    return `M${parent.x},${parent.y} C${x1},${y1} ${x2},${y2} ${child.x},${child.y}`;
  };

  return (
    <section className="card orgweb">
      <svg viewBox={`${C - half} ${C - half} ${2 * half} ${2 * half}`} style={half < C ? { maxHeight: Math.max(320, half * 1.1) } : undefined}
        role="img" aria-label={`Reporting lines for ${nodes.length} people`} onMouseLeave={() => setHover(null)}>
        <defs>
          <radialGradient id="webglow"><stop offset="0" stopColor="#e8f1ff" /><stop offset="1" stopColor="#ffffff" stopOpacity="0" /></radialGradient>
        </defs>
        <circle cx={C} cy={C} r={OUTER + 30} fill="url(#webglow)" />
        {/* the web: rings per level and faint spokes */}
        {rings.slice(1).map((r) => <circle key={r} cx={C} cy={C} r={r} className="webring" />)}
        {Array.from({ length: 16 }, (_, i) => {
          const [x, y] = polar(OUTER + 22, (i * Math.PI) / 8);
          return <line key={i} x1={C} y1={C} x2={x} y2={y} className="webspoke" />;
        })}
        {/* reporting lines */}
        {nodes.filter((n) => n.depth > 0).map((n, i) => {
          const parent = at.get(n.p.manager_id!)!;
          const on = active(n.p) && active(parent.p);
          return (
            <path key={n.p.id} d={link(parent, n)} pathLength={1} className={`weblink ${on ? "" : "dim"} ${lit?.has(n.p.id) && lit.has(parent.p.id) ? "hot" : ""}`}
              style={{ stroke: DEPT_COLOR[n.p.department], animationDelay: `${n.depth * 220 + (i % 20) * 12}ms` }} />
          );
        })}
        {/* people */}
        {nodes.map((n) => {
          const r = radius(n);
          const on = active(n.p);
          const right = Math.cos(n.angle) >= 0;
          const showLabel = (!isFiller(n.p) || match(n.p)) && n.depth > 0;
          const [lx, ly] = polar(rings[n.depth] + r + 6, n.angle);
          return (
            <g key={n.p.id} className={`webnode ${on ? "" : "dim"} ${match(n.p) ? "hit" : ""} ${selected === n.p.id ? "sel" : ""}`}
              style={{ animationDelay: `${n.depth * 220 + 150}ms` }}
              onMouseEnter={() => setHover(n.p.id)} onFocus={() => setHover(n.p.id)} onClick={() => onSelect(selected === n.p.id ? null : n.p.id)}
              onDoubleClick={() => onOpen(n.p)}
              tabIndex={0} role="button" aria-label={`${n.p.name}, ${n.p.title}`} onKeyDown={(e) => e.key === "Enter" && onSelect(n.p.id)}>
              <circle cx={n.x} cy={n.y} r={r + 3} className="webhalo" />
              <circle cx={n.x} cy={n.y} r={r} fill={DEPT_COLOR[n.p.department] ?? "#5b6b7c"} />
              {r >= 12 && n.p.photo && (<>
                <clipPath id={`ph${n.p.id}`}><circle cx={n.x} cy={n.y} r={r} /></clipPath>
                <image href={n.p.photo} x={n.x - r} y={n.y - r} width={2 * r} height={2 * r} clipPath={`url(#ph${n.p.id})`} preserveAspectRatio="xMidYMid slice" />
              </>)}
              {r >= 12 && !n.p.photo && <text x={n.x} y={n.y + 4} className="webinit" style={{ fontSize: r >= 19 ? 13 : 10 }}>{initials(n.p.name)}</text>}
              {n.depth === 0 && <text x={n.x} y={n.y + r + 18} className="weblabel root">{n.p.name}</text>}
              {showLabel && (
                <text x={lx} y={ly + 4} className="weblabel" textAnchor={right ? "start" : "end"}>{n.p.name.replace(" Demo", "")}</text>
              )}
            </g>
          );
        })}
        {/* + and − next to the hovered or selected person */}
        {actions && btnNodes.map((n) => {
          const r = radius(n);
          const out = Math.cos(n.angle) >= 0 ? 1 : -1;
          const bx = n.x + out * (r + 4), by = n.y - r - 6;
          return (
            <g key={`b${n.p.id}`} className="webbtns">
              <g className="webbtn add" role="button" aria-label={`Add a reportee to ${n.p.name}`} onClick={() => actions.add(n.p)}>
                <circle cx={bx} cy={by} r={11} /><text x={bx} y={by + 5}>+</text><title>{`Add a reportee to ${n.p.name}`}</title>
              </g>
              {!actions.rootIds.includes(n.p.id) && (
                <g className="webbtn remove" role="button" aria-label={`Remove ${n.p.name}`} onClick={() => actions.remove(n.p)}>
                  <circle cx={bx + out * 26} cy={by} r={11} /><text x={bx + out * 26} y={by + 5}>−</text><title>{`Remove ${n.p.name}`}</title>
                </g>
              )}
            </g>
          );
        })}
        {/* full name on hover */}
        {tipNode && (() => {
          const w = Math.max(tipNode.p.name.length, (tipNode.p.title ?? "").length * 0.82) * 8.6 + 28;
          const r = radius(tipNode);
          const tx = Math.min(Math.max(tipNode.x - w / 2, 4), SIZE - w - 4), ty = tipNode.y + r + 12;
          return (
            <g className="webtip" pointerEvents="none">
              <rect x={tx} y={ty} width={w} height={46} rx={9} />
              <text x={tx + 12} y={ty + 19} className="tname">{tipNode.p.name}</text>
              <text x={tx + 12} y={ty + 37} className="ttitle">{tipNode.p.title}</text>
            </g>
          );
        })()}
      </svg>
      <div className="webside">
        {shown ? (
          <>
            <b>{shown.p.name}</b>
            <span className="muted small">{shown.p.title} · {shown.p.department}{shown.p.team && shown.p.team !== shown.p.department ? ` · ${shown.p.team}` : ""}</span>
            <span className="small">Manager: {shown.p.manager_id ? byId.get(shown.p.manager_id)?.name : "nobody (top of the organisation)"}</span>
            {shown.kids.length > 0 && <span className="small">{shown.kids.length} reportee{shown.kids.length > 1 ? "s" : ""}</span>}
            {shown.p.stage !== "hidden" && <span className="small">Self-appraisal: <span className={`chip ${(STAGE[shown.p.stage] ?? STAGE.not_started).cls}`}>{(STAGE[shown.p.stage] ?? STAGE.not_started).text}</span></span>}
            {pinned ? (
              <div className="sideacts">
                {actions && <button className="primary" onClick={() => actions.record(shown.p)}>{shown.p.department === "Leadership" ? "Open profile" : "Open employee record"}</button>}
                {actions && <span className="muted small">Goals, Jira work, appraisal, review and rating. Opening it is logged.</span>}
                <button onClick={() => onOpen(shown.p)}>View profile</button>
                {actions && <div className="row">
                  <button onClick={() => actions.add(shown.p)}>+ Add reportee</button>
                  {!actions.rootIds.includes(shown.p.id) && <button className="danger" onClick={() => actions.remove(shown.p)}>− Remove</button>}
                </div>}
                <button className="linkbtn small" onClick={() => onSelect(null)}>Clear selection</button>
              </div>
            ) : <span className="muted small">{actions ? "Click to select and see actions." : "Click to select; double-click for the profile."}</span>}
          </>
        ) : (
          <>
            <b>Reporting lines</b>
            <span className="muted small">Each line joins a person to their manager. Rings are levels: the centre is the top.</span>
            <span className="muted small">Hover a person for their full name and their line to the top. {actions ? "Click to select them for actions; use + and − to add or remove people." : "View only: only HR can change the organisation."}</span>
            <span className="muted small">Small dots are numbered sample people.</span>
          </>
        )}
        <div className="weblegend">
          {org.departments.map((d) => <span key={d.name}><i style={{ background: DEPT_COLOR[d.name] }} />{d.name} {d.people}</span>)}
        </div>
      </div>
    </section>
  );
}

function Profile({ p, byId, onClose, onOpen }: { p: OrgPerson; byId: Map<number, OrgPerson>; onClose: () => void; onOpen: (p: OrgPerson) => void }) {
  const boss = p.manager_id ? byId.get(p.manager_id) : undefined;
  const reports = [...byId.values()].filter((x) => x.manager_id === p.id);
  const s = STAGE[p.stage] ?? STAGE.not_started;
  useEffect(() => {
    const esc = (e: KeyboardEvent) => e.key === "Escape" && onClose();
    window.addEventListener("keydown", esc);
    return () => window.removeEventListener("keydown", esc);
  }, [onClose]);
  const years = p.start_date ? Math.max(0, Math.floor((Date.parse("2026-12-21") - Date.parse(p.start_date)) / 3.156e10)) : null;
  return (
    <>
      <div className="drawerback" onClick={onClose} />
      <div className="drawer" role="dialog" aria-label={`${p.name} profile`}>
        <button className="drawerx" onClick={onClose} aria-label="Close">✕</button>
        <div className="drawerhead">
          <span className="oav big" style={{ background: DEPT_COLOR[p.department] ?? "#5b6b7c" }}>{initials(p.name)}</span>
          <div><h2>{p.name}</h2><p className="muted">{p.title}</p></div>
        </div>
        <dl className="facts">
          <dt>Department</dt><dd>{p.department}{p.team && p.team !== p.department ? ` · ${p.team}` : ""}</dd>
          <dt>Manager</dt><dd>{boss ? <button className="linkbtn small" onClick={() => onOpen(boss)}>{boss.name}</button> : "—"}</dd>
          <dt>Location</dt><dd>{p.location ?? "—"}</dd>
          <dt>Started</dt><dd>{p.start_date ? `${fullDay(p.start_date)}${years !== null ? ` · ${years < 1 ? "under 1 year" : `${years} year${years > 1 ? "s" : ""}`}` : ""}` : "—"}</dd>
          {p.stage !== "hidden" && <>
            <dt>Q4 goals</dt><dd>{p.goals ?? <span className="muted">Not shown to HR</span>}</dd>
            <dt>Self-appraisal</dt><dd><span className={`chip ${s.cls}`}>{s.text}</span></dd>
          </>}
        </dl>
        {reports.length > 0 && (
          <>
            <h3>Reportees <small className="muted">{reports.length}</small></h3>
            <div className="drawerlist">{reports.slice(0, 12).map((r) => <Person key={r.id} p={r} onOpen={onOpen} />)}</div>
            {reports.length > 12 && <p className="muted small">and {reports.length - 12} more</p>}
          </>
        )}
        <ProfileActions p={p} />
        {p.stage !== "hidden" && <p className="muted small">The employee record holds goals, Jira work, the self-appraisal, the manager's review and any rating. Opening it needs a reason and is logged.</p>}
      </div>
    </>
  );
}

/** HR only: the role this person's goal sheet is recommended for. Without a choice it is taken from their department. */
function GoalRole({ p }: { p: OrgPerson }) {
  const [info, setInfo] = useState<{ role: string; source: "hr" | "department"; roles: string[] } | null>(null);
  const [err, setErr] = useState("");
  useEffect(() => { setInfo(null); setErr(""); api.get<typeof info>(`/hr/people/${p.id}/goal-role`).then(setInfo).catch((e) => setErr((e as Error).message)); }, [p.id]);
  const set = async (role: string) => {
    setErr("");
    try { setInfo(await api.put<NonNullable<typeof info>>(`/hr/people/${p.id}/goal-role`, { role })); } catch (e) { setErr((e as Error).message); }
  };
  if (!info && !err) return null;
  return (
    <div className="goalrole">
      <h3>Goal role</h3>
      {info && (
        <div className="row">
          <select value={info.source === "hr" ? info.role : ""} onChange={(e) => set(e.target.value)} aria-label="Goal role">
            <option value="">From department ({info.source === "department" ? info.role : "…"})</option>
            {info.roles.map((r) => <option key={r} value={r}>{r}</option>)}</select>
          <span className="muted small">{info.source === "hr" ? "Set by HR" : "Taken from the department"}. The AI recommends this person's goals and weightage for this role; only HR can change it.</span>
        </div>
      )}
      {err && <p className="error">{err}</p>}
    </div>
  );
}

function ProfileActions({ p }: { p: OrgPerson }) {
  const a = useContext(ActionsCtx);
  if (!a) return null;
  return (
    <div className="sideacts">
      <GoalRole p={p} />
      <button className="primary" onClick={() => a.record(p)}>{p.department === "Leadership" ? "Open profile" : "Open employee record"}</button>
      <div className="row">
        <button onClick={() => a.add(p)}>+ Add reportee</button>
        {!a.rootIds.includes(p.id) && <button className="danger" onClick={() => a.remove(p)}>− Remove</button>}
      </div>
    </div>
  );
}

export function Modal({ title, onClose, children, wide }: { title: string; onClose: () => void; children: ReactNode; wide?: boolean }) {
  useEffect(() => {
    const esc = (e: KeyboardEvent) => e.key === "Escape" && onClose();
    window.addEventListener("keydown", esc);
    return () => window.removeEventListener("keydown", esc);
  }, [onClose]);
  return (
    <>
      <div className="drawerback modalback" onClick={onClose} />
      <div className={`modal ${wide ? "wide" : ""}`} role="dialog" aria-modal="true" aria-label={title}>
        <button className="drawerx" onClick={onClose} aria-label="Close">✕</button>
        <h2>{title}</h2>
        {children}
      </div>
    </>
  );
}

const LOCATIONS = ["London", "Bengaluru", "Pune", "Dallas", "Remote"];

/** Everyone below a person in the reporting tree. */
function below(id: number, byId: Map<number, OrgPerson>): Set<number> {
  const kids = new Map<number, number[]>();
  byId.forEach((p) => p.manager_id && kids.set(p.manager_id, [...(kids.get(p.manager_id) ?? []), p.id]));
  const out = new Set<number>();
  const stack = [...(kids.get(id) ?? [])];
  while (stack.length) { const x = stack.pop()!; if (!out.has(x)) { out.add(x); stack.push(...(kids.get(x) ?? [])); } }
  return out;
}

/** A searchable list of people to pick from. */
function PersonPicker({ people, byId, onPick, note }: { people: OrgPerson[]; byId: Map<number, OrgPerson>; onPick: (p: OrgPerson) => void; note?: (p: OrgPerson) => string | null }) {
  const [q, setQ] = useState("");
  const query = q.trim().toLowerCase();
  const list = people.filter((p) => !query || p.name.toLowerCase().includes(query) || (p.title ?? "").toLowerCase().includes(query) || p.department.toLowerCase().includes(query))
    .sort((a, b) => Number(isFiller(a)) - Number(isFiller(b)) || a.name.localeCompare(b.name));
  return (
    <div className="picker">
      <input autoFocus placeholder="Search by name, job title or department" value={q} onChange={(e) => setQ(e.target.value)} />
      <div className="pickerlist">
        {list.slice(0, 60).map((p) => {
          const blocked = note?.(p);
          const boss = p.manager_id ? byId.get(p.manager_id) : undefined;
          return (
            <button key={p.id} className="pickrow" disabled={!!blocked} onClick={() => onPick(p)}>
              <span className="oav" style={{ background: DEPT_COLOR[p.department] ?? "#5b6b7c" }}>{initials(p.name)}</span>
              <span className="grow"><b>{p.name}</b><small>{p.title} · {p.department}{boss ? ` · manager ${boss.name}` : ""}</small></span>
              {blocked && <small className="muted">{blocked}</small>}
            </button>
          );
        })}
        {list.length === 0 && <p className="muted small">No one matches.</p>}
      </div>
    </div>
  );
}

function AddPerson({ manager, departments, byId, onClose, onDone }: {
  manager: OrgPerson; departments: string[]; byId: Map<number, OrgPerson>; onClose: () => void; onDone: (text: string) => void;
}) {
  const [mode, setMode] = useState<"new" | "existing">("new");
  const [pick, setPick] = useState<OrgPerson | null>(null);
  const [f, setF] = useState({ name: "", title: "", department: manager.department, team: manager.team ?? "", location: manager.location ?? "London", start_date: "2026-12-21" });
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  // Moving someone above the manager under them would create a loop, so the manager's own chain is not offered.
  const chain = new Set<number>([manager.id]);
  for (let m = manager.manager_id; m; m = byId.get(m)?.manager_id ?? null) chain.add(m);
  const candidates = [...byId.values()].filter((p) => p.manager_id !== null);
  const blockedNote = (p: OrgPerson) => chain.has(p.id) ? (p.id === manager.id ? "This is the manager" : "Above this manager") : p.manager_id === manager.id ? "Already reports here" : null;
  const save = async () => {
    setBusy(true);
    setError(null);
    try {
      await api.post("/hr/people", { ...f, manager_id: manager.id });
      onDone(`${f.name} was added under ${manager.name}. The change is logged.`);
    } catch (e) { setError((e as Error).message); }
    setBusy(false);
  };
  const move = async () => {
    if (!pick) return;
    setBusy(true);
    setError(null);
    try {
      await api.post(`/hr/people/${pick.id}/manager`, { manager_id: manager.id });
      onDone(`${pick.name} is now a reportee of ${manager.name}, no longer of ${byId.get(pick.manager_id!)?.name}. The change is logged.`);
    } catch (e) { setError((e as Error).message); }
    setBusy(false);
  };
  const oldBoss = pick?.manager_id ? byId.get(pick.manager_id) : undefined;
  return (
    <Modal title={`Add a reportee to ${manager.name}`} onClose={onClose}>
      <div className="seg modeseg" role="tablist">
        <button role="tab" aria-selected={mode === "new"} className={mode === "new" ? "on" : ""} onClick={() => { setMode("new"); setPick(null); setError(null); }}>New person</button>
        <button role="tab" aria-selected={mode === "existing"} className={mode === "existing" ? "on" : ""} onClick={() => { setMode("existing"); setError(null); }}>Existing person</button>
      </div>
      {mode === "existing" && !pick && (
        <>
          <p className="muted small">Pick someone who is already a reportee of another manager. You confirm before anything changes.</p>
          <PersonPicker people={candidates} byId={byId} onPick={setPick} note={blockedNote} />
        </>
      )}
      {mode === "existing" && pick && (
        <div className="confirmbox">
          <p><b>{pick.name}</b> ({pick.title}) is a reportee of <b>{oldBoss?.name ?? "nobody"}</b> today.</p>
          <p>Move them to <b>{manager.name}</b>? They will stop reporting to {oldBoss?.name}.</p>
          {pick.department !== manager.department && <p className="warnbox">Their department changes from {pick.department} to {manager.department}.</p>}
          {pick.direct_reports > 0 && <p className="muted small">Their own {pick.direct_reports} reportee{pick.direct_reports > 1 ? "s" : ""} move with them.</p>}
          {error && <p className="error">{error}</p>}
          <div className="row right">
            <button onClick={() => setPick(null)}>Back</button>
            <button className="primary" disabled={busy} onClick={move}>{busy ? "Moving…" : `Yes, move to ${manager.name}`}</button>
          </div>
        </div>
      )}
      {mode === "new" && (<>
      <p className="muted small">Sample data for the demo. The new person is a reportee of {manager.name} ({manager.title}).</p>
      <div className="formgrid">
        <label>Full name<input autoFocus value={f.name} maxLength={80} placeholder="e.g. Asha Demo" onChange={(e) => setF({ ...f, name: e.target.value })} /></label>
        <label>Job title<input value={f.title} maxLength={120} placeholder="e.g. Software Engineer" onChange={(e) => setF({ ...f, title: e.target.value })} /></label>
        <label>Department<select value={f.department} onChange={(e) => setF({ ...f, department: e.target.value })}>{departments.map((d) => <option key={d}>{d}</option>)}</select></label>
        <label>Team<input value={f.team} maxLength={80} onChange={(e) => setF({ ...f, team: e.target.value })} /></label>
        <label>Location<select value={f.location} onChange={(e) => setF({ ...f, location: e.target.value })}>{LOCATIONS.map((l) => <option key={l}>{l}</option>)}</select></label>
        <label>Start date<input type="date" value={f.start_date} onChange={(e) => setF({ ...f, start_date: e.target.value })} /></label>
      </div>
      {error && <p className="error">{error}</p>}
      <div className="row right">
        <button onClick={onClose}>Cancel</button>
        <button className="primary" disabled={busy || f.name.trim().length < 2 || !f.title.trim()} onClick={save}>{busy ? "Adding…" : "Add person"}</button>
      </div>
      </>)}
    </Modal>
  );
}

/**
 * Remove a person. For a manager: "Yes" moves all their reports to the removed person's own manager;
 * "No" lets HR choose another manager (a reportee can be chosen to take the removed person's place).
 */
function RemovePerson({ p, byId, onClose, onDone }: { p: OrgPerson; byId: Map<number, OrgPerson>; onClose: () => void; onDone: (text: string) => void }) {
  const [step, setStep] = useState<"ask" | "pick" | "confirm">(p.direct_reports > 0 ? "ask" : "confirm");
  const [successor, setSuccessor] = useState<OrgPerson | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const boss = p.manager_id ? byId.get(p.manager_id) : undefined;
  const reports = [...byId.values()].filter((x) => x.manager_id === p.id);
  const deeper = below(p.id, byId);
  reports.forEach((r) => deeper.delete(r.id));
  const candidates = [...byId.values()].filter((x) => x.id !== p.id && !deeper.has(x.id));
  const target = successor ?? boss;
  const remove = async () => {
    setBusy(true);
    setError(null);
    try {
      const r = await api.del<{ reports_moved: number }>(`/hr/people/${p.id}${successor ? `?new_manager_id=${successor.id}` : ""}`);
      const promoted = successor && successor.manager_id === p.id;
      onDone(`${p.name} was removed.${r.reports_moved ? promoted
        ? ` ${successor!.name} takes their place; the other ${r.reports_moved - 1} report${r.reports_moved - 1 === 1 ? "" : "s"} now report to ${successor!.name}.`
        : ` ${r.reports_moved} report${r.reports_moved > 1 ? "s" : ""} moved to ${target?.name}.` : ""} Their records are kept and the change is logged.`);
    } catch (e) { setError((e as Error).message); }
    setBusy(false);
  };
  return (
    <Modal title={`Remove ${p.name}?`} onClose={onClose}>
      <p>{p.name} ({p.title}, {p.department}) will leave the organisation chart and the cycle figures. Their goals, appraisal and history are kept.</p>
      {step === "ask" && (
        <div className="confirmbox">
          <p><b>{p.name} manages {p.direct_reports} {p.direct_reports > 1 ? "people" : "person"}.</b> Move all of them to <b>{boss?.name}</b> ({boss?.title}), {p.name}'s manager?</p>
          <div className="row right">
            <button onClick={() => setStep("pick")}>No, choose another manager</button>
            <button className="primary" onClick={() => { setSuccessor(null); setStep("confirm"); }}>Yes, move to {boss?.name}</button>
          </div>
        </div>
      )}
      {step === "pick" && (
        <>
          <p className="muted small">Choose the new manager for {p.name}'s {p.direct_reports} report{p.direct_reports > 1 ? "s" : ""}. Picking one of them promotes that person into {p.name}'s place.</p>
          <PersonPicker people={candidates} byId={byId} onPick={(x) => { setSuccessor(x); setStep("confirm"); }} />
          <div className="row right"><button onClick={() => setStep("ask")}>Back</button></div>
        </>
      )}
      {step === "confirm" && (
        <div className="confirmbox">
          {p.direct_reports > 0 && (successor && successor.manager_id === p.id
            ? <p className="warnbox">{successor.name} takes {p.name}'s place under {boss?.name}; the other {p.direct_reports - 1} report{p.direct_reports - 1 === 1 ? "" : "s"} will report to {successor.name}.</p>
            : <p className="warnbox">All {p.direct_reports} reportee{p.direct_reports > 1 ? "s" : ""} ({reports.slice(0, 3).map((r) => r.name).join(", ")}{reports.length > 3 ? ", …" : ""}) will report to <b>{target?.name}</b>.</p>)}
          <p className="muted small">The change is logged.</p>
          {error && <p className="error">{error}</p>}
          <div className="row right">
            {p.direct_reports > 0 && <button onClick={() => setStep(successor ? "pick" : "ask")}>Back</button>}
            <button onClick={onClose}>Cancel</button>
            <button className="danger solid" disabled={busy} onClick={remove}>{busy ? "Removing…" : "Remove"}</button>
          </div>
        </div>
      )}
    </Modal>
  );
}

const REASONS = ["Appraisal cycle support", "Calibration", "Employee request", "Manager request", "Other HR case"];

/** The employee record: opened only with a stated reason, and every opening is logged. */
function RecordPanel({ p, onClose }: { p: OrgPerson; onClose: () => void }) {
  const leadership = p.department === "Leadership";  // HR sees only the profile of the Leadership team
  const reason = REASONS[0];  // the record opens straight away; the opening is still logged (with this standard reason)
  const [rec, setRec] = useState<HrRecord | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);
  /** HR only, once the employee has submitted: the whole record as one file (the download is logged like the opening). */
  const download = async () => {
    setError(null); setSaving(true);
    try {
      const res = await fetch(`/api/hr/people/${p.id}/record/download?reason=${encodeURIComponent(reason)}`, { credentials: "same-origin" });
      if (!res.ok) throw new Error(((await res.json().catch(() => ({}))) as { detail?: string }).detail ?? res.statusText);
      const name = /filename="?([^";]+)"?/.exec(res.headers.get("content-disposition") ?? "")?.[1] ?? `self-appraisal-${p.name}.html`;
      const a = document.createElement("a");
      a.href = URL.createObjectURL(await res.blob()); a.download = name; document.body.appendChild(a); a.click(); a.remove(); URL.revokeObjectURL(a.href);
    } catch (e) { setError((e as Error).message); }
    setSaving(false);
  };
  const open = async () => {
    setError(null);
    try { setRec(await api.get<HrRecord>(`/hr/people/${p.id}/record?reason=${encodeURIComponent(reason)}`)); } catch (e) { setError((e as Error).message); }
  };
  useEffect(() => { open(); }, [p.id]);
  return (
    <Modal title={`Employee record · ${p.name}`} onClose={onClose} wide>
      <p className="muted">{p.title} · {p.department}{rec?.person.manager ? ` · manager ${rec.person.manager}` : ""}</p>
      {!rec && !error && <p className="muted">Opening the record…</p>}
      {!rec && error && <div><p className="error">{error}</p><button onClick={open}>Try again</button></div>}
      {rec && rec.profile_only && (
        <div className="record">
          <p className="okbox small">This view is logged.</p>
          <h3>Profile</h3>
          <dl className="facts">
            <dt>Name</dt><dd>{rec.person.name}</dd>
            <dt>Job title</dt><dd>{rec.person.title ?? "—"}</dd>
            <dt>Department</dt><dd>{rec.person.department ?? "—"}</dd>
            <dt>Manager</dt><dd>{rec.person.manager ?? "Nobody (top of the organisation)"}</dd>
            <dt>Location</dt><dd>{rec.person.location ?? "—"}</dd>
            <dt>Start date</dt><dd>{rec.person.start_date ? fullDay(rec.person.start_date) : "—"}</dd>
          </dl>
          <p className="warnbox small">{rec.note}</p>
        </div>
      )}
      {rec && !rec.profile_only && (
        <div className="record">
          <p className="okbox small">This view is logged.</p>
          <h3>Goals and evidence <small className="muted">{rec.goals.length}</small></h3>
          {rec.goals.length === 0 && <p className="muted small">No goals in {rec.cycle.replace("-", " ")}.</p>}
          {rec.goals.map((g) => (
            <div key={g.id} className="recgoal">
              <div className="row"><b className="grow">{g.title}</b><span className="muted small">{g.weight} weightage</span>{statusChip(g.status)}</div>
              {g.jira.length > 0 && <ul className="reclist">{g.jira.map((j) => (
                <li key={j.key}><code>{j.key}</code> {j.summary}
                  <span className="muted small"> · {j.status} · {(j.contribution_roles?.length ? j.contribution_roles : [j.contribution_role]).map(label).join(", ")}{j.effort ? ` · effort ${label(j.effort)}` : ""}</span>
                  {j.approval_status && <span className={`chip ${j.approval_status === "approved" ? "ok" : j.approval_status === "rejected" ? "bad" : "info"}`}>{label(j.approval_status)}</span>}
                  {j.description && <div className="small muted">{j.description}</div>}
                  {j.manager_comment && <div className="small muted">Manager: {j.manager_comment}</div>}</li>))}</ul>}
              {g.jira.length === 0 && <p className="muted small">No evidence linked yet.</p>}
            </div>
          ))}
          <div className="row"><h3 className="grow">Self-appraisal</h3>
            {rec.appraisal?.status === "submitted"
              ? <button className="primary" onClick={download} disabled={saving} title="Download the complete submitted self-appraisal: goals, Jira evidence and approvals, the manager's review">{saving ? "Preparing…" : "⇩ Download"}</button>
              : <span className="muted small">{rec.appraisal ? "Download is available once the employee submits" : ""}</span>}</div>
          {error && <p className="error">{error}</p>}
          {!rec.appraisal ? <p className="muted small">Not started.</p> : (
            <>
              <p className="small">{label(rec.appraisal.status)} · version {rec.appraisal.version}{rec.appraisal.summary ? ` · ${rec.appraisal.summary}` : ""}</p>
              {rec.appraisal.goals.flatMap((g) => g.claims.map((c, i) => (
                <div key={`${g.goal_id}-${i}`} className="claim small">{c.text}
                  <div>{c.evidence_refs.map((r) => <code key={r}>{r}</code>)}<span className={`src ${c.source_type}`}>{label(c.source_type)}</span>
                    {c.label === "unverified" && <span className="chip warn">Unverified</span>}</div>
                </div>)))}
            </>
          )}
          <h3>Manager review and rating</h3>
          {!rec.review ? <p className="muted small">No review yet.</p> : (
            <dl className="facts">
              <dt>Status</dt><dd>{label(rec.review.status)}{rec.review.acknowledged ? " · acknowledged by the employee" : ""}</dd>
              <dt>Rating</dt><dd>{rec.review.rating ?? <span className="muted">No rating entered</span>}</dd>
              <dt>Feedback</dt><dd>{rec.review.feedback || <span className="muted">None yet</span>}</dd>
            </dl>
          )}
          <p className="muted small">{rec.note}</p>
        </div>
      )}
    </Modal>
  );
}

// ---------------------------------------------------------------- documents

/** Minimal, safe Markdown: headings, paragraphs, lists, task lists, tables, quotes and **bold**. No raw HTML. */
function inline(text: string): ReactNode[] {
  return text.split(/(\*\*[^*]+\*\*)/g).map((part, i) => (part.startsWith("**") && part.endsWith("**") ? <b key={i}>{part.slice(2, -2)}</b> : part));
}

/** Same slug as the backend's section ids (`<file>#<section-slug>`), so search results and citations can jump to a heading. */
const sectionSlug = (s: string) => s.toLowerCase().replace(/[^a-z0-9]+/g, "-").replace(/^-+|-+$/g, "");
const sectionAnchor = (heading: string) => `sec-${sectionSlug(heading)}`;

/** Wraps the matched word stems (from the server, alias forms included: "weightage" also marks "Weights") in <mark>. */
function highlight(text: string, words: string[]): ReactNode[] {
  if (!words.length) return [text];
  const re = new RegExp(`(${[...words].sort((a, b) => b.length - a.length).map((w) => w.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")).join("|")})`, "gi");
  return text.split(re).map((part, i) => (i % 2 ? <mark key={i}>{part}</mark> : part));
}

function Markdown({ text }: { text: string }) {
  const out: ReactNode[] = [];
  const lines = text.split(/\r?\n/);
  let i = 0;
  while (i < lines.length) {
    const line = lines[i];
    if (!line.trim()) { i++; continue; }
    if (line.startsWith("## ")) { out.push(<h3 key={i} id={sectionAnchor(line.slice(3))}>{inline(line.slice(3))}</h3>); i++; continue; }
    if (line.startsWith("> ")) { out.push(<p key={i} className="docnote">{inline(line.slice(2))}</p>); i++; continue; }
    if (line.startsWith("|")) {
      const rows: string[][] = [];
      while (i < lines.length && lines[i].startsWith("|")) {
        if (!/^\|\s*-/.test(lines[i])) rows.push(lines[i].split("|").slice(1, -1).map((c) => c.trim()));
        i++;
      }
      out.push(<table key={`t${i}`} className="doctable"><thead><tr>{rows[0].map((c, j) => <th key={j}>{inline(c)}</th>)}</tr></thead>
        <tbody>{rows.slice(1).map((r, k) => <tr key={k}>{r.map((c, j) => <td key={j}>{inline(c)}</td>)}</tr>)}</tbody></table>);
      continue;
    }
    if (/^(- |\d+\. )/.test(line)) {
      const ordered = /^\d+\. /.test(line);
      const items: string[] = [];
      while (i < lines.length && /^(- |\d+\. )/.test(lines[i])) { items.push(lines[i].replace(/^(- |\d+\. )/, "")); i++; }
      const li = items.map((t, k) => t.startsWith("[ ] ") ? <li key={k} className="task"><span className="box" />{inline(t.slice(4))}</li> : <li key={k}>{inline(t)}</li>);
      out.push(ordered ? <ol key={`l${i}`}>{li}</ol> : <ul key={`l${i}`}>{li}</ul>);
      continue;
    }
    const para: string[] = [];
    while (i < lines.length && lines[i].trim() && !/^(## |> |\||- |\d+\. )/.test(lines[i])) { para.push(lines[i]); i++; }
    out.push(<p key={`p${i}`}>{inline(para.join(" "))}</p>);
  }
  return <div className="doc">{out}</div>;
}

type GTemplate = { id: number; filename: string; title: string; uploaded_at: string; uploaded_by: string | null; types: { name: string; goals: string[] }[]; goals: number };

/** HR's template for Goals and goal types: an Excel file whose goal types and goal names become a person's goal sheet when HR applies it. */
function GoalsTemplate() {
  const tpl = useLoad<{ template: GTemplate | null }>("/hr/goal-template");
  const org = useLoad<Org>("/hr/org");
  const [busy, setBusy] = useState<string | null>(null);
  const [msg, setMsg] = useState<{ ok: boolean; text: string } | null>(null);
  const file = useRef<HTMLInputElement>(null);
  const t = tpl.data?.template ?? null;
  const people = [...(org.data?.people ?? [])].sort((x, y) => x.name.localeCompare(y.name));
  const upload = async (f: File | undefined) => {
    if (!f) return;
    if (t && !window.confirm("Replace the current template for Goals and types with this file? People who already have a sheet keep it until you apply the new one.")) { if (file.current) file.current.value = ""; return; }
    setBusy("upload"); setMsg(null);
    try {
      const b64: string = await new Promise((ok, no) => { const r = new FileReader(); r.onload = () => ok(String(r.result).split(",")[1] ?? ""); r.onerror = () => no(new Error("The file could not be read")); r.readAsDataURL(f); });
      tpl.setData(await api.post<{ template: GTemplate | null }>("/hr/goal-template", { filename: f.name, content_base64: b64 }));
      setMsg({ ok: true, text: "Template uploaded. Only its goal types and goal names are used; weightage and descriptions in the file are not." });
    } catch (e) { setMsg({ ok: false, text: (e as Error).message }); }
    setBusy(null);
    if (file.current) file.current.value = "";
  };
  const applyAll = async () => {
    if (!window.confirm(`Give everyone (about ${people.length} people) this template as their goal sheet? A sheet someone already has is replaced: their goals and Jira evidence move to the new sheet, and they submit to their manager again. Executives are left out.`)) return;
    setBusy("all"); setMsg(null);
    try {
      const r = await api.post<{ applied: number; roles: Record<string, number>; source: string }>("/hr/goal-template/apply-all", { replace_existing: true });
      setMsg({ ok: true, text: `Applied to ${r.applied} people. The AI ${r.source === "ai" ? "recommended" : "(fixed rules) recommended"} descriptions and weightage once per role: ${Object.entries(r.roles).map(([k, v]) => `${k} ${v}`).join(", ")}.` });
    } catch (e) { setMsg({ ok: false, text: (e as Error).message }); }
    setBusy(null);
  };
  return (
    <section className="card gt-card">
      <div className="row"><h2>Template for Goals and types</h2>
        <span className="right"><input ref={file} type="file" accept=".xlsx" hidden onChange={(e) => upload(e.target.files?.[0])} />
          <button onClick={() => file.current?.click()} disabled={busy !== null} title="Upload an Excel goal sheet (columns Variables, KRA's and Detailed Goal Description). Only the goal types and goal names are used.">{busy === "upload" ? "Uploading…" : t ? "⇪ Replace template" : "⇪ Import template"}</button></span></div>
      {t ? (
        <>
          <p className="muted small">{t.filename} · uploaded by {t.uploaded_by ?? "HR"} on {fullDay(t.uploaded_at.slice(0, 10))} · {t.types.length} goal types, {t.goals} goals</p>
          <ul className="gt-types">{t.types.map((x) => <li key={x.name}><b>{x.name}</b> <span className="muted small">{x.goals.join(" · ")}</span></li>)}</ul>
          <div className="row gt-apply">
            <button className="primary" onClick={applyAll} disabled={busy !== null} title="Gives every person this template as their goal sheet">{busy === "all" ? "Applying…" : "Apply"}</button>
          </div>
        </>
      ) : <p className="muted">No template yet. Import an Excel goal sheet; its goal types and goal names become the template. Employees cannot import a sheet themselves.</p>}
      {msg && <p className={msg.ok ? "okbox" : "error"}>{msg.text}</p>}
    </section>
  );
}

export function HrDocuments() {
  const list = useLoad<HrDoc[]>("/hr/documents");
  const [slug, setSlug] = useState<string | null>(null);
  const [doc, setDoc] = useState<HrDoc | null>(null);
  const [jump, setJump] = useState<string | null>(null);  // section id to scroll to once its document is shown
  const [q, setQ] = useState("");
  const [ask, setAsk] = useState<HrDocAsk | null>(null);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  useEffect(() => { if (!slug && list.data?.length) setSlug(list.data[0].slug); }, [list.data]);
  useEffect(() => { if (slug) api.get<HrDoc>(`/hr/documents/${slug}`).then(setDoc).catch(() => setDoc(null)); }, [slug]);
  useEffect(() => {
    if (!jump || !doc || doc.slug !== jump.split("#")[0]) return;
    const el = document.getElementById(`sec-${jump.split("#")[1]}`);
    if (el) {
      el.scrollIntoView({ behavior: "smooth", block: "start" });
      el.classList.add("hd-flash");
      setTimeout(() => el.classList.remove("hd-flash"), 1800);
    } else document.querySelector(".docview")?.scrollIntoView({ behavior: "smooth", block: "start" });  // "Overview": top of the document
    setJump(null);
  }, [jump, doc]);
  const open = (id: string) => { setSlug(id.split("#")[0]); setJump(id); };
  /** AI search: an answer from the HR documents only, citing the sections it used (sections found by BM25 in code). */
  const run = async () => {
    const text = q.trim();
    if (!text) return;
    setBusy(true); setErr(null);
    try { setAsk(await api.post<HrDocAsk>("/hr/documents/ask", { question: text })); }
    catch (e) { setErr((e as Error).message); } finally { setBusy(false); }
  };
  const clear = () => { setQ(""); setAsk(null); setErr(null); };
  if (list.error) return <p className="error">{list.error}</p>;
  return (
    <>
      <PageHead title="HR documents" sub="Guides, checklists and templates for the appraisal cycle · sample documents for the demo" />
      <GoalsTemplate />
      <section className="card hd-search">
        <form className="hd-bar" onSubmit={(e) => { e.preventDefault(); run(); }}>
          <input value={q} onChange={(e) => setQ(e.target.value)} maxLength={2000} aria-label="Search the HR documents"
            placeholder="Search the HR documents, for example: ratings, weights, manager review deadline" />
          <button type="submit" className="primary" disabled={!q.trim() || busy}>{busy ? "Searching…" : "✦ Search"}</button>
          {ask && <button type="button" className="linkbtn small" onClick={clear}>Clear</button>}
        </form>
        <p className="muted small hd-hint">AI search answers from these HR documents only and cites the sections it used; click a source to open it. It says when the documents don't cover a question and never suggests a rating, promotion or pay for anyone.</p>
        {err && <p className="error">{err}</p>}
        {ask && (() => {
          const a = ask.answer;
          const cited = new Set(a?.parts.flatMap((p) => p.sources.map((x) => x.id)) ?? []);
          // Sources: the sections the answer cites; if the AI is unavailable, the sections the search found.
          const sources = a ? ask.results.filter((h) => cited.has(h.id)) : ask.results;
          return (
            <div className={`hd-answer ${a?.basis ?? "unavailable"}`}>
              <p className="hd-label"><span className="tag aitag">AI answer</span>
                <span className="muted small">{a?.basis === "documents" ? "From the HR documents only · check the sources"
                  : a?.basis === "not_found" ? "Not in the HR documents" : a?.basis === "declined" ? "Declined" : "AI unavailable"}</span>
              </p>
              {ask.note && <p className="hd-note">{ask.note}</p>}
              {a?.parts.map((p, i) => (
                <p key={i} className="hd-part">{p.text}
                  {p.sources.map((x) => (
                    <button key={x.id} className="hd-src" onClick={() => open(x.id)} title={`Open ${x.title} › ${x.section}`}>{x.title} › {x.section}</button>
                  ))}
                </p>
              ))}
              {(ask.also_searched?.guide.length || ask.also_searched?.ai.length) ? (
                <p className="muted small hd-also">Also searched for{ask.also_searched.guide.length > 0 && <> <b>{ask.also_searched.guide.join(", ")}</b> (from the HR search guide)</>}
                  {ask.also_searched.guide.length > 0 && ask.also_searched.ai.length > 0 && " and"}
                  {ask.also_searched.ai.length > 0 && <> <b>{ask.also_searched.ai.join(", ")}</b> (AI keywords)</>}.</p>
              ) : null}
              {sources.length > 0 && (
                <div className="hd-hits">
                  <p className="muted small">{a ? "Sources" : "Matching sections"}</p>
                  {sources.map((h) => (
                    <button key={h.id} className="hd-hit" onClick={() => open(h.id)}>
                      <span className="hd-where"><span className="tag">{h.category}</span><b>{h.title}</b><span className="muted">› {h.section}</span></span>
                      <span className="hd-snip">{highlight(h.snippet, ask.highlight ?? [])}</span>
                    </button>
                  ))}
                </div>
              )}
            </div>
          );
        })()}
      </section>
      <div className="grid docs">
        <div className="doclist">
          {list.data?.map((x) => (
            <button key={x.slug} className={`doccard ${slug === x.slug ? "on" : ""}`} onClick={() => setSlug(x.slug)}>
              <span className="tag">{x.category}</span>
              <b>{x.title}</b>
              <small className="muted">{x.summary}</small>
              {x.updated && <small className="muted">Updated {day(x.updated)}</small>}
            </button>
          ))}
        </div>
        <section className="card docview">
          {!doc && <p className="muted">Pick a document.</p>}
          {doc && (
            <>
              <div className="dochead"><span className="tag">{label(doc.category)}</span>{doc.updated && <span className="muted small">Updated {fullDay(doc.updated)}</span>}
                <button className="right" onClick={() => window.print()}>Print</button></div>
              <h2 className="plain doctitle">{doc.title}</h2>
              <Markdown text={doc.body ?? ""} />
            </>
          )}
        </section>
      </div>
    </>
  );
}

// ---------------------------------------------------------------- HR cycle dashboard: one team's progress as a tree

type TeamPerson = {
  id: number; name: string; title: string | null; manager_id: number | null; private: boolean;
  reports_to: { name: string; title: string | null; department: string | null } | null;
  goals: { agreed: number; waiting_manager: number; with_employee: number } | null;
  stage: string; review: "none" | "pending" | "in_progress" | "done" | null;
  as_manager: { reports: number; goals_to_agree: number; jira_to_approve: number; reviews_pending: number; reviews_done: number } | null;
};
type TeamProgressData = { team: string; label: string; people: TeamPerson[]; note: string };

const REVIEW: Record<string, { text: string; cls: string }> = {
  pending: { text: "Manager review pending", cls: "warn" }, in_progress: { text: "Manager review in progress", cls: "info" },
  done: { text: "Manager review done", cls: "ok" },
};

/** A team's reporting tree for HR: each person's goals, self-appraisal and review, and what is waiting on each manager. */
export function TeamProgress({ departmentId, onClose }: { departmentId: number; onClose: () => void }) {
  const d = useLoad<TeamProgressData>(`/hr/cycle-dashboard/teams/${departmentId}`, [departmentId]);
  const [closed, setClosed] = useState<Record<number, boolean>>({});
  const [viewing, setViewing] = useState<TeamPerson | null>(null);  // the person whose submitted self-appraisal HR is reading in the popup
  if (d.error) return <section className="card"><p className="error">{d.error}</p></section>;
  if (!d.data) return <section className="card skeleton" style={{ height: 160 }} />;
  const people = d.data.people;
  const kids = new Map<number, TeamPerson[]>();
  people.forEach((p) => p.manager_id && kids.set(p.manager_id, [...(kids.get(p.manager_id) ?? []), p]));
  const roots = people.filter((p) => !p.manager_id);
  const node = (p: TeamPerson, depth: number): ReactNode => {
    const ch = kids.get(p.id) ?? [];
    const open = !closed[p.id];
    const s = STAGE[p.stage] ?? STAGE.not_started;
    return (
      <li key={p.id} className="tp-node">
        <div className="tp-row" style={{ marginLeft: depth * 26 }}>
          {ch.length > 0
            ? <button className="tp-toggle" aria-label={open ? `Close ${p.name}'s team` : `Open ${p.name}'s team`} onClick={() => setClosed({ ...closed, [p.id]: open })}>{open ? "▾" : "▸"}</button>
            : <span className="tp-toggle" />}
          <span className="oav" style={{ background: "#5b6b7c" }}>{initials(p.name)}</span>
          <span className="tp-who"><b>{p.name}</b><small className="muted">{p.title}{p.reports_to ? ` · manager ${p.reports_to.name}` : ""}</small></span>
          <span className="tp-facts">
            {p.private ? <span className="chip grey">Leadership: profile only</span> : (<>
              {p.goals && (p.goals.agreed + p.goals.waiting_manager + p.goals.with_employee === 0
                ? <span className="chip grey">No goals yet</span>
                : <>
                  {p.goals.agreed > 0 && <span className="chip ok">{p.goals.agreed} goal{p.goals.agreed > 1 ? "s" : ""} agreed</span>}
                  {p.goals.waiting_manager > 0 && <span className="chip info">{p.goals.waiting_manager} submitted, waiting for manager</span>}
                  {p.goals.with_employee > 0 && <span className="chip grey">{p.goals.with_employee} back with employee</span>}
                </>)}
              <span className={`chip ${s.cls}`}>Self-appraisal: {s.text.toLowerCase()}</span>
              {p.review && REVIEW[p.review] && <span className={`chip ${REVIEW[p.review].cls}`}>{REVIEW[p.review].text}</span>}
              {["submitted", "in_review", "reviewed", "acknowledged"].includes(p.stage) &&
                <button className="small tp-view" onClick={() => setViewing(p)} title="Open everything this person submitted: goals, Jira evidence, approvals, self-appraisal and the manager's review">View details</button>}
            </>)}
          </span>
        </div>
        {p.as_manager && (
          <p className="tp-mgr muted small" style={{ marginLeft: depth * 26 + 64 }}>
            Manages {p.as_manager.reports}: <b>{p.as_manager.reviews_pending}</b> review{p.as_manager.reviews_pending === 1 ? "" : "s"} pending ·{" "}
            <b>{p.as_manager.reviews_done}</b> done · <b>{p.as_manager.goals_to_agree}</b> goal{p.as_manager.goals_to_agree === 1 ? "" : "s"} to agree ·{" "}
            <b>{p.as_manager.jira_to_approve}</b> Jira link{p.as_manager.jira_to_approve === 1 ? "" : "s"} to approve
          </p>
        )}
        {open && ch.length > 0 && <ul className="tp-list">{ch.map((c) => node(c, depth + 1))}</ul>}
      </li>
    );
  };
  return (
    <section className="card tp" id="team-progress">
      <div className="row tp-head">
        <h2 className="plain">{d.data.team} · {d.data.label}</h2>
        <span className="muted small">{people.length} {people.length === 1 ? "person" : "people"}</span>
        <button className="linkbtn small right" onClick={onClose}>Close</button>
      </div>
      <ul className="tp-list">{roots.map((r) => node(r, 0))}</ul>
      <p className="muted small">{d.data.note} Managers' counts cover all their reportees, including those in other teams.</p>
      {viewing && <RecordPanel p={{ id: viewing.id, name: viewing.name, title: viewing.title, department: d.data.team } as OrgPerson} onClose={() => setViewing(null)} />}
    </section>
  );
}
