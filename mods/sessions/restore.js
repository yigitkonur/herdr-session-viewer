// Brings a session back: to its tab when it is running, through the archive when it was
// archived, else in a new tab of the space (its own folder) with the resume command typed in.
import { spaces, panes, shared, run, exec, notify, layout } from "herdr";
import { resumeLine } from "./data.js";

const qualify = (machine, addr) => (machine && addr && !addr.includes("/") ? machine + "/" + addr : addr);

export function liveAddress(s, live, machine) {
  for (const [addr, key] of Object.entries(live ?? {})) if (key === s.key) return qualify(machine, addr);
  return null;
}

// session id -> archive record, for one machine. shared("archive.items") is large: build this
// once per render, not per row.
export function archivedIndex(machine) {
  const out = new Map();
  if (!hasArchiveMod()) return out;
  for (const rec of Object.values(shared("archive.items") ?? {})) {
    if ((rec.machine ?? null) !== (machine ?? null)) continue;
    for (const t of rec.tabs ?? []) for (const term of t.terms ?? []) if (term.session) out.set(term.session, rec);
  }
  return out;
}

// archive.restore-<id> only works while the archive mod runs in the layout; without it an
// archived session resumes like any other (in a new tab).
export function hasArchiveMod(node = layout()) {
  if (!node) return false;
  if (node.content?.mod === "archive") return true;
  return (node.children ?? []).some((n) => hasArchiveMod(n)) || (node.floating ?? []).some((n) => hasArchiveMod(n));
}

export function archivedItem(s, machine, index) {
  return (index ?? archivedIndex(machine)).get(s.id) ?? null;
}

export function goTo(addr) {
  const pane = panes().find((p) => p.terminal === addr);
  if (!pane) return false;
  const space = spaces().find((sp) => sp.tabs.some((t) => t.id === pane.tab));
  if (space && !space.active) run("space.select", { id: space.id });
  run("tab.select", { id: pane.tab });
  run("pane.focus", { terminal: addr });
  return true;
}

// cx: an async context (from cx.spawn). Resolves a short word for the result.
export async function resume(cx, s, { space, machine, root, live, focus = true }) {
  const addr = liveAddress(s, live, machine);
  if (addr && goTo(addr)) return "shown";
  const item = archivedItem(s, machine);
  if (item) {
    run("archive.restore-" + item.id);
    return "archive";
  }
  const line = resumeLine(s);
  if (!line || !space) throw new Error("this session can't be resumed");
  const sp = spaces().find((x) => x.id === space);
  if (!sp) throw new Error("the space is gone");
  // Claude finds a session through its folder: when that folder is gone, recreate it (empty)
  // instead of starting in the root, where "claude --resume" would not find the session.
  let folder = s.exists ? s.cwd : root;
  if (!s.exists && s.tool === "claude" && s.cwd) {
    const mk = await exec("mkdir", ["-p", s.cwd], { on: machine ?? undefined }).catch(() => null);
    if (mk?.code === 0) folder = s.cwd;
  }
  const before = new Set(sp.tabs.map((t) => t.id));
  const name = (s.title || "").replace(/\s+/g, " ").trim().slice(0, 36) || undefined;
  run("tab.new", { space, folder, name, focus });
  let term = null;
  for (let i = 0; i < 120 && !term; i++) {
    await cx.sleep(100);
    const now = spaces().find((x) => x.id === space);
    const fresh = (now?.tabs ?? []).filter((t) => !before.has(t.id));
    for (const t of fresh) {
      const p = panes().find((x) => x.tab === t.id && x.terminal);
      if (p) term = p.terminal;
    }
  }
  if (!term) throw new Error("the new tab didn't show up");
  const r = await exec("hc", ["send", term, line]);
  if (r.code !== 0) throw new Error("couldn't type into " + term + ": " + (r.stderr || r.stdout).trim());
  return "new";
}
