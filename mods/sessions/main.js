// Sessions: every Claude Code, Codex and agy conversation that ran in a space's folder, newest
// last message first, with full-text search and one-step resume. Opens as a dialog from the
// space badge in the tab bar (sheet-tabs-plus), the space menu, Cmd-O or the palette.
// props: { space?, editPath? } (default: the shown space).
// Data comes from scanner.py on the space's machine; see data.js and restore.js.

import { View, div, svg, image } from "gpui-kit";
import { v_flex, h_flex, InputState, Input, TextView, ScrollHandle } from "gpui-base";
import { spaces, panes, theme, shared, setShared, closeOverlay, props, checking, exec, notify, pickFolder, run, nextCommand } from "herdr";
import { scan, resumeLine, q } from "./data.js";
import { resume, liveAddress, archivedItem, archivedIndex } from "./restore.js";

const TOOL = {
  claude: { name: "Claude", hue: "#d97757", logo: "mods/sessions/logos/claude.png" },
  codex: { name: "Codex", hue: "#19b38a", logo: "mods/sessions/logos/codex.png", logoLight: "mods/sessions/logos/codex-light.png" },
  agy: { name: "agy", hue: "#7c8cf8", logo: "mods/sessions/logos/gemini.png" },
};
const MARK = { ansi6: "#22a99a", ansi3: "#e3814f", ansi4: "#5b8def", ansi5: "#8b7cf6", ansi2: "#3fae6a", ansi1: "#d9649a" };
const BOLD = ".SystemUIFont";

// The Codex mark is white; light themes get a dark copy.
function luminance(hex) {
  const m = /^#?([0-9a-f]{6})/i.exec(String(hex ?? ""));
  if (!m) return 0;
  const [r, g, b] = [0, 2, 4].map((i) => parseInt(m[1].slice(i, i + 2), 16) / 255)
    .map((v) => (v <= 0.03928 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4));
  return 0.2126 * r + 0.7152 * g + 0.0722 * b;
}
const logoOf = (tool, t) => (tool.logoLight && luminance(t.background) > 0.34 ? tool.logoLight : tool.logo);
const PAGE = 200;
// QuickJS has no Intl: toLocaleString ignores its options, so months are spelled out here.
const MONTHS = ["January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December"];
const mon = (d) => MONTHS[d.getMonth()].slice(0, 3);
const MAX_BODY = 6000;

function ago(ts, now = Date.now()) {
  if (!ts) return "";
  const m = Math.max(0, Math.round((now - ts) / 60000));
  if (m < 1) return "now";
  if (m < 60) return m + "m";
  const h = Math.round(m / 60);
  if (h < 24) return h + "h";
  const d = Math.round(h / 24);
  if (d < 7) return d + "d";
  const dt = new Date(ts);
  return dt.getFullYear() === new Date(now).getFullYear() ? mon(dt) + " " + dt.getDate() : mon(dt) + " " + dt.getFullYear();
}

function clock(ts) {
  if (!ts) return "";
  const d = new Date(ts);
  const p = (n) => String(n).padStart(2, "0");
  const today = new Date().toDateString() === d.toDateString();
  return (today ? "" : mon(d) + " " + d.getDate() + " ") + p(d.getHours()) + ":" + p(d.getMinutes());
}

function dayOf(ts, now = new Date()) {
  if (!ts) return "Undated";
  const d = new Date(ts);
  const start = new Date(now.getFullYear(), now.getMonth(), now.getDate()).getTime();
  if (ts >= start) return "Today";
  if (ts >= start - 86400000) return "Yesterday";
  if (ts >= start - 6 * 86400000) return "This week";
  const label = MONTHS[d.getMonth()];
  return d.getFullYear() === now.getFullYear() ? label : label + " " + d.getFullYear();
}

const fold = (s) => String(s ?? "").toLowerCase().replace(/ı/g, "i").normalize("NFKD").replace(/[\u0300-\u036f]/g, "");
const words = (query) => (query.replace(/^(you|me|user|ai|claude|codex|agy|assistant):/i, "").match(/"[^"]+"|\S+/g) ?? []).map((w) => w.replace(/"/g, "")).filter(Boolean);

function segments(snippet) {
  const out = [];
  const s = String(snippet ?? "").replace(/\s+/g, " ");
  let hit = false, buf = "";
  for (const ch of s) {
    if (ch === "\u0002" || ch === "\u0003") {
      if (buf) out.push({ text: buf, hit });
      buf = "";
      hit = ch === "\u0002";
    } else buf += ch;
  }
  if (buf) out.push({ text: buf, hit });
  return out;
}

function toolSummary(tools) {
  const counts = new Map();
  for (const t of tools ?? []) {
    const name = String(t).split(":")[0].trim() || "tool";
    counts.set(name, (counts.get(name) ?? 0) + 1);
  }
  return [...counts.entries()].sort((a, b) => b[1] - a[1]).slice(0, 6).map(([n, c]) => (c > 1 ? n + " ×" + c : n));
}

function spaceFill(t, sp) {
  const c = (shared("space.colors") ?? {})[sp?.id] ?? "ansi6";
  if (typeof c === "string" && /^#[0-9a-f]{6}/i.test(c)) return c.slice(0, 7);
  return MARK[c] ?? t[c] ?? t.accent;
}

function spacePlace(sp) {
  const tabs = new Set((sp?.tabs ?? []).map((c) => c.id));
  return panes().find((p) => tabs.has(p.tab) && p.cwd)?.cwd || sp?.folder || "";
}

function short(path, home) {
  if (!path) return "";
  return home && (path === home || path.startsWith(home + "/")) ? "~" + path.slice(home.length) : path;
}

export default class Sessions extends View {
  init(p, cx) {
    const pr = { ...(p ?? {}) };
    // The space menu's Sessions / Path… rows leave their space here just before opening us.
    const ask = shared("sessions.open");
    if (ask && Date.now() - (ask.at ?? 0) < 5000) {
      pr.space ??= ask.space;
      pr.editPath ??= ask.editPath;
      setShared("sessions.open", null);
    }
    this.spaceId = pr.space ?? spaces().find((s) => s.active)?.id ?? null;
    this.query = "";
    this.qtoken = 0;
    this.ptoken = 0;
    this.tool = "all";
    this.showAuto = false;
    this.limit = PAGE;
    this.list = null;
    this.results = null;
    this.searching = false;
    this.live = {};
    this.previews = new Map();
    this.sel = null;
    this.busy = null;
    this.error = null;
    this.closed = false;
    this.editingPath = Boolean(pr.editPath);
    this.handle = cx.focus_handle();
    this.listScroll = ScrollHandle.new();
    this.prevScroll = ScrollHandle.new();
    this.input = InputState.new({ placeholder: "Search titles and every message…   you: only yours · ai: only replies · \"exact phrase\"" });
    this.input.on("change", (_e, cx) => this.onQuery(cx));
    this.input.on("submit", (_e, cx) => this.resumeSelected(cx, true));
    this.pathInput = InputState.new({ placeholder: "/absolute/folder on this space's machine" });
    this.pathInput.on("submit", (_e, cx) => this.savePath(this.pathInput.value(), cx));
    this.focusSearch();
    if (checking()) return;
    cx.timer.after(250, () => this.focusSearch());
    // Commands for scripts and other agents while the dialog is open (no arguments, so the
    // value rides in the name): sessions.select-<tool>-<id>, sessions.query-<text>,
    // sessions.resume, sessions.resume-bg, sessions.up/down, sessions.tool-<all|claude|codex|agy>.
    cx.spawn(async (cx) => {
      for (;;) {
        const c = await nextCommand();
        if (this.closed) return;
        this.command(String(c ?? ""), cx);
        cx.notify();
      }
    });
    cx.spawn(async (cx) => {
      await this.resolveRoot(cx);
      if (this.editingPath) { this.pathInput.set_value(this.root ?? ""); this.pathInput.focus(); }
      await this.refresh(cx);
    });
  }

  async close() { this.closed = true; }

  command(c, cx) {
    const list = this.shown();
    if (c === "focus") this.focusSearch();
    else if (c === "down" || c === "up") this.move(list, c === "down" ? 1 : -1, cx);
    else if (c === "resume" || c === "resume-bg") this.resumeSelected(cx, c === "resume");
    else if (c.startsWith("tool-")) this.setTool(c.slice(5), cx);
    else if (c.startsWith("space-")) {
      const id = c.slice(6);
      if (spaces().some((s) => s.id === id) && id !== this.spaceId) {
        this.spaceId = id;
        this.list = null;
        this.results = null;
        this.sel = null;
        this.previews.clear();
        cx.spawn(async (cx) => { await this.resolveRoot(cx); await this.refresh(cx); });
      }
    }
    else if (c.startsWith("query-")) { this.input.set_value(c.slice(6)); this.onQuery(cx); }
    else if (c.startsWith("select-")) {
      const m = /^select-(claude|codex|agy)-(.+)$/.exec(c);
      const key = m ? m[1] + ":" + m[2] : null;
      const all = [...(this.results?.sessions ?? []), ...(this.list?.sessions ?? [])];
      const s = all.find((x) => x.key === key);
      if (s) {
        if (s.auto && !this.showAuto) this.showAuto = true;
        if (this.tool !== "all" && this.tool !== s.tool) this.tool = "all";
        this.sel = s.key;
        this.scrollToSel = true;
      }
    }
  }

  space() { return spaces().find((s) => s.id === this.spaceId) ?? null; }
  machine() { return this.space()?.machine ?? null; }

  focusSearch() { if (this.editingPath) this.pathInput.focus(); else this.input.focus(); }

  dismiss() {
    this.closed = true;
    closeOverlay(props().overlay);
  }

  // --- where to look ---------------------------------------------------------------------

  async resolveRoot(cx) {
    const want = this.spaceId; // a space- command can switch spaces while this runs
    const sp = this.space();
    const on = this.machine() ?? undefined;
    const custom = (shared("space.paths") ?? {})[this.spaceId] || null;
    const h = await exec("sh", ["-c", 'printf %s "$HOME"'], { on }).catch(() => null);
    this.home = h?.code === 0 ? h.stdout.trim() : null;
    let folder = custom || spacePlace(sp) || this.home || "";
    let root = folder;
    if (!custom && folder) {
      const g = await exec("git", ["rev-parse", "--path-format=absolute", "--show-toplevel"], { cwd: folder, on }).catch(() => null);
      if (g?.code === 0 && g.stdout.trim()) root = g.stdout.trim();
    }
    const roots = [root];
    const w = await exec("git", ["worktree", "list", "--porcelain"], { cwd: root, on }).catch(() => null);
    if (w?.code === 0) {
      for (const line of w.stdout.split("\n")) {
        const m = /^worktree (.+)$/.exec(line);
        if (m && !roots.includes(m[1])) roots.push(m[1]);
      }
    }
    if (want !== this.spaceId) return;
    this.custom = Boolean(custom);
    this.root = root;
    this.roots = roots;
    const stored = localStorage.getItem("sub:" + this.spaceId);
    this.sub = stored == null ? root !== this.home : stored === "1";
    const cached = localStorage.getItem(this.cacheKey());
    if (cached && !this.list) {
      try { this.list = JSON.parse(cached); this.list.stale = true; } catch {}
    }
    cx.notify();
  }

  cacheKey() { return "list:" + (this.machine() ?? "") + ":" + (this.roots ?? []).join("|") + ":" + (this.sub ? 1 : 0); }

  args(more = {}) { return { roots: this.roots, sub: this.sub, auto: true, ...more }; }

  async refresh(cx) {
    if (!this.roots?.length) return;
    const token = (this.rtoken = (this.rtoken ?? 0) + 1);
    const machine = this.machine();
    this.loading = true;
    cx.notify();
    scan("live", { roots: this.roots }, machine).then((r) => {
      if (token !== this.rtoken || this.closed) return;
      this.live = r?.live ?? {};
      cx.notify();
    });
    let budget = 0.6;
    for (let i = 0; i < 40 && token === this.rtoken && !this.closed; i++) {
      const r = await scan("list", this.args({ budget }), machine);
      if (token !== this.rtoken || this.closed) return;
      if (r.error) {
        this.error = r.error;
        this.loading = false;
        cx.notify();
        return;
      }
      this.error = null;
      this.list = r;
      if (!r.pending) {
        try { localStorage.setItem(this.cacheKey(), JSON.stringify({ ...r, sessions: r.sessions.slice(0, 400) })); } catch {}
      }
      cx.notify();
      if (!r.pending) break;
      budget = 2.0;
      if (this.query) this.runSearch(cx, this.qtoken);
    }
    this.loading = false;
    if (this.query) this.runSearch(cx, this.qtoken);
    cx.notify();
  }

  // --- search ------------------------------------------------------------------------------

  onQuery(cx) {
    const v = this.input.value();
    if (v === this.query) return;
    this.query = v;
    this.limit = PAGE;
    const token = ++this.qtoken;
    if (!v.trim()) {
      this.results = null;
      this.searching = false;
      cx.notify();
      return;
    }
    this.searching = true;
    cx.notify();
    cx.timer.after(160, (cx) => { if (token === this.qtoken) this.runSearch(cx, token); });
  }

  runSearch(cx, token) {
    if (!this.roots?.length || !this.query.trim()) return;
    const query = this.query;
    cx.spawn(async (cx) => {
      const r = await scan("search", this.args({ q: query, budget: 0.4 }), this.machine());
      if (token !== this.qtoken || this.closed) return;
      this.searching = false;
      if (r.error) this.searchError = r.error;
      else { this.searchError = null; this.results = { ...r, q: query }; }
      cx.notify();
    });
  }

  shown() {
    const base = this.query.trim()
      ? (this.results && this.results.q === this.query ? this.results.sessions : this.quickFilter())
      : (this.list?.sessions ?? []);
    return base.filter((s) => (this.showAuto || !s.auto) && (this.tool === "all" || s.tool === this.tool));
  }

  // While the scanner works: what the titles and last messages already say.
  quickFilter() {
    const ws = words(this.query).map(fold);
    const prev = this.results?.sessions;
    if (prev && this.results.q && this.query.startsWith(this.results.q)) {
      return prev.filter((s) => ws.every((w) => fold([s.title, s.last_user, s.snippet, s.cwd, s.branch, s.model].join(" ")).includes(w) || s.hits));
    }
    return (this.list?.sessions ?? []).filter((s) => ws.every((w) => fold([s.title, s.last_user, s.cwd, s.branch, s.model, s.id].join(" ")).includes(w)));
  }

  // --- selection and preview -----------------------------------------------------------------

  selected(list) {
    let s = list.find((x) => x.key === this.sel);
    if (!s && list.length) { s = list[0]; this.sel = s.key; }
    return s ?? null;
  }

  move(list, by, cx) {
    if (!list.length) return;
    let i = list.findIndex((x) => x.key === this.sel);
    i = Math.max(0, Math.min(list.length - 1, (i < 0 ? 0 : i) + by));
    if (i >= this.limit) this.limit = i + PAGE;
    this.sel = list[i].key;
    this.scrollToSel = true;
    cx.notify();
  }

  previewKey(s) { return s.key + "|" + (s.hit_seq ? this.query : "") + "|" + (s.msgs ?? 0); }

  ensurePreview(s, cx) {
    const k = this.previewKey(s);
    if (this.previews.has(k) || this.wantPreview === k) return;
    this.wantPreview = k;
    const token = ++this.ptoken;
    cx.timer.after(110, (cx) => {
      if (token !== this.ptoken || this.closed) return;
      cx.spawn(async (cx) => {
        const r = s.hit_seq
          ? await scan("around", { key: s.key, seq: s.hit_seq, before: 4, limit: 40 }, this.machine())
          : await scan("read", { key: s.key, limit: 30, q: this.query }, this.machine());
        if (this.closed) return;
        this.previews.set(k, { ...r, focus: s.hit_seq ?? null });
        if (this.previews.size > 60) this.previews.delete(this.previews.keys().next().value);
        if (this.wantPreview === k) { this.wantPreview = null; this.scrollPreview = true; }
        cx.notify();
      });
    });
  }

  loadEarlier(s, pv, cx) {
    const first = pv.messages?.[0]?.seq;
    if (!first || first <= 1 || pv.loadingEarlier) return;
    pv.loadingEarlier = true;
    cx.notify();
    cx.spawn(async (cx) => {
      const r = await scan("read", { key: s.key, before: first, limit: 30 }, this.machine());
      pv.loadingEarlier = false;
      if (!r.error) { pv.messages = [...(r.messages ?? []), ...pv.messages]; pv.prepended = (r.messages ?? []).length; }
      cx.notify();
    });
  }

  // --- actions ---------------------------------------------------------------------------------

  context() { return { space: this.spaceId, machine: this.machine(), root: this.root, live: this.live }; }

  resumeSelected(cx, focus) {
    if (this.editingPath) return;
    const s = this.selected(this.shown());
    if (s) this.doResume(s, focus, cx);
  }

  doResume(s, focus, cx) {
    if (this.busy) return;
    this.busy = s.key;
    cx.notify();
    cx.spawn(async (cx) => {
      try {
        const how = await resume(cx, s, { ...this.context(), focus });
        if (how === "new" && !focus) notify({ title: "Opened in background", body: s.title ?? s.id, level: "success", timeout: 4000 });
        if (focus || how !== "new") this.dismiss();
      } catch (e) {
        notify({ title: "Couldn't resume", body: String(e?.message ?? e), level: "error" });
      }
      this.busy = null;
      cx.notify();
    });
  }

  copyCommand(s, cx) {
    const line = resumeLine(s);
    if (!line) return;
    const text = (s.exists && s.cwd ? "cd " + q(s.cwd) + " && " : "") + line;
    cx.write_to_clipboard(text);
    notify({ title: "Copied", body: text, level: "info", timeout: 3000 });
  }

  setTool(tool, cx) { this.tool = tool; this.limit = PAGE; cx.notify(); }

  toggleSub(cx) {
    this.sub = !this.sub;
    localStorage.setItem("sub:" + this.spaceId, this.sub ? "1" : "0");
    this.list = null;
    this.results = null;
    cx.spawn(async (cx) => { await this.refresh(cx); });
    cx.notify();
  }

  async savePath(path, cx) {
    const p = String(path ?? "").trim().replace(/\/+$/, "");
    if (!p) return;
    const on = this.machine() ?? undefined;
    const t = await exec("test", ["-d", p], { on }).catch(() => null);
    if (t?.code !== 0) { this.pathError = "No such folder on " + (this.machine() ?? "this computer"); cx.notify(); return; }
    this.pathError = null;
    setShared("space.paths", { ...(shared("space.paths") ?? {}), [this.spaceId]: p });
    await this.rescope(cx);
  }

  async clearPath(cx) {
    const all = { ...(shared("space.paths") ?? {}) };
    delete all[this.spaceId];
    setShared("space.paths", all);
    await this.rescope(cx);
  }

  async rescope(cx) {
    this.editingPath = false;
    this.list = null;
    this.results = null;
    this.previews.clear();
    this.focusSearch();
    await this.resolveRoot(cx);
    await this.refresh(cx);
  }

  startEditPath(cx) {
    this.editingPath = true;
    this.pathError = null;
    this.pathInput.set_value(this.root ?? "");
    this.pathInput.focus();
    cx.notify();
  }

  // --- drawing -----------------------------------------------------------------------------------

  chip(t, id, label, on, onClick) {
    return h_flex().id(id).h(26).px(10).gap(5).flex_none().items_center().rounded(7).text_size(12).cursor_pointer()
      .bg(on ? t.selected : t.popover).text_color(on ? t.foreground : t.muted)
      .hover((s) => s.bg(on ? t.selected : t.hover).text_color(t.foreground))
      .on_mouse_down("left", (_e, cx) => cx.stop_propagation())
      .on_click((_e, cx) => onClick(cx))
      .children(Array.isArray(label) ? label : [label]);
  }

  button(t, id, label, onClick, primary = false, disabled = false) {
    return h_flex().id(id).h(30).px(12).gap(6).flex_none().items_center().rounded(8).text_size(12.5)
      .bg(primary ? (disabled ? t.raised : t.solid) : t.raised).text_color(primary ? (disabled ? t.dim : t.solid_foreground) : t.foreground)
      .when(!disabled, (el) => el.cursor_pointer().hover((s) => s.opacity(0.88)).on_click((_e, cx) => onClick(cx)))
      .on_mouse_down("left", (_e, cx) => cx.stop_propagation())
      .children(Array.isArray(label) ? label : [label]);
  }

  header(t, sp, counts) {
    const fill = spaceFill(t, sp);
    const name = sp?.name ?? "Space";
    const machine = sp?.machine ?? null;
    const initial = [...name][0]?.toUpperCase() ?? "?";
    const logo = (shared("space.logos") ?? {})[sp?.id]?.path || null;
    const tile = logo
      ? div().size(20).rounded(6).flex_none().bg("#1d232b").flex().items_center().justify_center().child(image(logo).size(13).rounded(3))
      : div().size(20).rounded(6).flex_none().bg(fill).flex().items_center().justify_center().text_size(11.5).text_color("#ffffff").child(initial);
    const n = (k) => counts?.[k] ?? 0;
    const label = (tool, text) => [
      ...(tool ? [image(logoOf(TOOL[tool], t)).size(13).flex_none()] : []),
      div().child(text),
      div().text_color(t.dim).child(String(tool ? n(tool) : n("all"))),
    ];
    return h_flex().h(56).flex_none().px(18).gap(12).items_center().border_b(1).border_color(t.border)
      .child(tile)
      .child(v_flex().min_w(0).gap(1)
        .child(div().text_size(9.5).font_family(BOLD).font_semibold().text_color(fill).child((machine ?? "this computer").toUpperCase() + " · SESSIONS"))
        .child(h_flex().gap(8).items_center().min_w(0)
          .child(div().text_size(14.5).text_color(t.foreground).truncate().max_w(260).child(name))
          .child(div().id("root-path").min_w(0).max_w(420).truncate().text_size(11.5).text_color(t.dim).cursor_pointer()
            .hover((s) => s.text_color(t.foreground)).tooltip("Change the folder this space's sessions come from")
            .on_click((_e, cx) => this.startEditPath(cx))
            .child(short(this.root, this.home) + (this.custom ? "  ·  set by you" : "") + ((this.roots?.length ?? 0) > 1 ? "  +" + (this.roots.length - 1) + " worktree" + (this.roots.length > 2 ? "s" : "") : "")))))
      .child(div().flex_1())
      .child(h_flex().gap(2).items_center()
        .child(this.chip(t, "tool-all", label(null, "All"), this.tool === "all", (cx) => this.setTool("all", cx)))
        .child(this.chip(t, "tool-claude", label("claude", "Claude"), this.tool === "claude", (cx) => this.setTool("claude", cx)))
        .child(this.chip(t, "tool-codex", label("codex", "Codex"), this.tool === "codex", (cx) => this.setTool("codex", cx)))
        .child(this.chip(t, "tool-agy", label("agy", "agy"), this.tool === "agy", (cx) => this.setTool("agy", cx))))
      .child(div().w(1).h(18).bg(t.border))
      .child(this.chip(t, "toggle-sub", [div().child((this.sub ? "✓ " : "") + "Subfolders")], this.sub, (cx) => this.toggleSub(cx)))
      .child(this.chip(t, "toggle-auto", [div().child((this.showAuto ? "✓ " : "") + "Automation"), div().text_color(t.dim).child(String(n("auto")))], this.showAuto,
        (cx) => { this.showAuto = !this.showAuto; cx.notify(); }))
      .child(div().id("close").size(26).flex_none().flex().items_center().justify_center().rounded(7).text_color(t.dim).cursor_pointer()
        .hover((s) => s.bg(t.hover).text_color(t.foreground)).tooltip("Close (Esc)")
        .on_click(() => this.dismiss()).child(svg("mods/sessions/close.svg").size(12)));
  }

  pathEditor(t) {
    const local = !this.machine();
    const pane = spacePlace(this.space());
    return v_flex().flex_none().px(18).py(10).gap(8).border_b(1).border_color(t.border).bg(t.background)
      .child(div().text_size(12).text_color(t.muted).child("Sessions come from this folder" + (this.sub ? " and its subfolders" : "") + ". Resume falls back to it when a session's own folder is gone."))
      .child(h_flex().gap(8).items_center()
        .child(h_flex().flex_1().h(32).px(10).items_center().rounded(8).border_1().border_color(this.pathError ? t.blocked : t.accent).bg(t.popover)
          .child(Input.new(this.pathInput).flex_1().h_full().text_size(12.5).text_color(t.foreground)))
        .child(this.button(t, "path-save", "Save", (cx) => this.savePath(this.pathInput.value(), cx), true))
        .when(local, (el) => el.child(this.button(t, "path-pick", "Choose…", (cx) => {
          cx.spawn(async (cx) => { const f = await pickFolder({ prompt: "Use" }); if (f) await this.savePath(f, cx); });
        })))
        .when(Boolean(pane) && pane !== this.root, (el) => el.child(this.button(t, "path-pane", "This pane's folder", (cx) => this.savePath(pane, cx))))
        .when(this.custom, (el) => el.child(this.button(t, "path-auto", "Automatic", (cx) => this.clearPath(cx))))
        .child(this.button(t, "path-cancel", "Cancel", (cx) => { this.editingPath = false; this.focusSearch(); cx.notify(); })))
      .when(Boolean(this.pathError), (el) => el.child(div().text_size(11.5).text_color(t.blocked).child(this.pathError)));
  }

  status(t, list) {
    const parts = [];
    let color = t.dim;
    if (this.error) { parts.push(this.error); color = t.blocked; }
    else if (this.query.trim()) {
      if (this.searching) parts.push("Searching…");
      else if (this.searchError) { parts.push(this.searchError); color = t.blocked; }
      else parts.push(list.length + (list.length === 1 ? " session" : " sessions"));
    } else if (this.list) parts.push(list.length + (list.length === 1 ? " session" : " sessions"));
    const pending = this.list?.pending ?? 0;
    if (pending) parts.push("indexing " + pending + " more…");
    else if (!this.list && !this.error) parts.push("Reading sessions…");
    return div().flex_none().text_size(11.5).text_color(color).when(pending > 0 || this.searching, (el) => el.opacity(0.75)).child(parts.join(" · "));
  }

  row(t, s, on, now) {
    const tool = TOOL[s.tool] ?? TOOL.claude;
    const live = this.liveByKey.get(s.key) ?? null;
    const archived = !live && this.arch.get(s.id);
    const segs = s.snippet ? segments(s.snippet) : null;
    const second = segs
      ? h_flex().min_w(0).overflow_hidden().text_size(11.5).text_color(t.muted)
          .child(div().flex_none().text_color(t.dim).child(s.hit_role === "user" ? "You: " : tool.name + ": "))
          .children(segs.slice(0, 7).map((g) => div().flex_none().when(g.hit, (el) => el.bg(t.selection).text_color(t.foreground).rounded(3)).child(g.text)))
      : div().min_w(0).truncate().text_size(11.5).text_color(t.muted).child(s.last_user && s.last_user !== s.title ? s.last_user : (s.msgs ? s.msgs + " messages" : " "));
    const tags = [];
    if (live) tags.push(div().flex_none().text_size(10.5).text_color(t.ansi2 ?? "#3fae6a").child("● Live"));
    if (archived) tags.push(div().flex_none().text_size(10.5).text_color(t.dim).child("Archived"));
    else if (s.archived && s.tool === "codex") tags.push(div().flex_none().text_size(10.5).text_color(t.dim).child("archived in Codex"));
    if (s.rel) tags.push(div().flex_none().max_w(170).truncate().text_size(10.5).text_color(t.dim).child(s.rel));
    if (!s.exists) tags.push(div().flex_none().text_size(10.5).text_color(t.working).child("folder gone"));
    if (s.hits > 1) tags.push(div().flex_none().text_size(10.5).text_color(t.dim).child(s.hits + " hits"));
    return v_flex().id("row-" + s.key).w_full().flex_none().h(50).px(10).py(7).gap(3).rounded(8).cursor_pointer()
      .bg(on ? t.selected : t.popover)
      .when(!on, (el) => el.hover((st) => st.bg(t.hover)))
      .on_mouse_down("left", (_e, cx) => cx.stop_propagation())
      .on_click((e, cx) => {
        this.sel = s.key;
        if (e.click_count >= 2) this.doResume(s, true, cx);
        this.focusSearch();
        cx.notify();
      })
      .child(h_flex().gap(8).items_center().min_w(0)
        .child(image(logoOf(tool, t)).size(14).flex_none().when(Boolean(s.auto), (el) => el.opacity(0.5)))
        .child(div().flex_1().min_w(0).truncate().text_size(12.8).text_color(s.auto ? t.muted : t.foreground).child(s.title || s.id))
        .children(tags)
        .child(div().flex_none().w(36).text_size(11).text_color(t.dim).text_right().child(ago(s.last_ts, now))))
      .child(h_flex().pl(22).min_w(0).child(second));
  }

  listPane(t, list) {
    const now = Date.now();
    const kids = [];
    let selIndex = -1;
    let day = null;
    const upto = Math.min(list.length, this.limit);
    for (let i = 0; i < upto; i++) {
      const s = list[i];
      const d = dayOf(s.last_ts);
      if (d !== day) {
        day = d;
        kids.push(div().flex_none().px(10).pt(kids.length ? 12 : 4).pb(4).text_size(10.5).font_family(BOLD).font_semibold().text_color(t.dim).child(d.toUpperCase()));
      }
      if (s.key === this.sel) selIndex = kids.length;
      kids.push(this.row(t, s, s.key === this.sel, now));
    }
    if (list.length > upto) {
      kids.push(h_flex().id("more").flex_none().h(34).mx(4).mt(4).px(10).items_center().justify_center().rounded(8).text_size(12).text_color(t.muted).cursor_pointer()
        .hover((s) => s.bg(t.hover).text_color(t.foreground))
        .on_click((_e, cx) => { this.limit += PAGE; cx.notify(); })
        .child("Show " + Math.min(PAGE, list.length - upto) + " more of " + (list.length - upto)));
    }
    if (this.scrollToSel && selIndex >= 0) { this.listScroll.scroll_to_item(selIndex); this.scrollToSel = false; }
    return div().w(460).min_w(340).flex_shrink_0().h_full().relative().border_r(1).border_color(t.border)
      .child(v_flex().id("sessions-list").absolute().inset_0().overflow_y_scroll().track_scroll(this.listScroll).p(8).gap(2)
        .children(kids.length ? kids : [this.empty(t)]));
  }

  empty(t) {
    let text;
    if (this.error) text = "Couldn't read sessions: " + this.error;
    else if (!this.list) text = "Reading sessions…";
    else if (this.query.trim()) text = this.searching ? "Searching…" : "Nothing matches “" + this.query.trim() + "”" + (this.showAuto ? "." : ". Automation sessions are hidden.");
    else text = "No Claude, Codex or agy sessions in " + short(this.root, this.home) + (this.sub ? "" : ". Subfolders are off") + ".";
    return v_flex().p(16).gap(10).child(div().text_size(12.5).text_color(t.muted).child(text))
      .when(Boolean(this.error), (el) => el.child(this.button(t, "retry", "Try again", (cx) => cx.spawn(async (cx) => this.refresh(cx)))));
  }

  message(t, s, m, ws, focus) {
    const tool = TOOL[s.tool] ?? TOOL.claude;
    const you = m.role === "user";
    let body = m.text || "";
    if (body.length > MAX_BODY) body = body.slice(0, MAX_BODY) + "\n\n…";
    let view = TextView.markdown("msg-" + s.key + "-" + m.seq, body).raw_html(false).selectable(true);
    if (ws.length) {
      const low = fold(body);
      let n = 0;
      for (const w of ws) {
        if (!w) continue;
        // Word starts only, like the search itself (prefix match): "re" marks "rebase", not "Share".
        let at = low.indexOf(w);
        while (at >= 0 && n < 40) {
          if (at === 0 || !/[\p{L}\p{N}_]/u.test(low[at - 1])) { view = view.highlight_range(at, at + w.length, t.selection); n++; }
          at = low.indexOf(w, at + w.length);
        }
      }
    }
    const chips = toolSummary(m.tools);
    return v_flex().w_full().flex_none().gap(6).px(14).py(11).rounded(10)
      .bg(you ? t.raised : t.background).border_1().border_color(m.seq === focus ? t.accent : you ? t.raised : t.border)
      .child(h_flex().gap(8).items_center()
        .child(div().text_size(11.5).font_family(BOLD).font_semibold().text_color(you ? t.foreground : tool.hue).child(you ? "You" : tool.name))
        .child(div().text_size(11).text_color(t.dim).child(clock(m.ts)))
        .child(div().flex_1())
        .children(chips.map((c) => div().flex_none().px(6).h(18).flex().items_center().rounded(5).bg(t.raised).text_size(10.5).text_color(t.muted).child(c))))
      .when(Boolean(body.trim()), (el) => el.child(div().text_size(12.8).text_color(t.foreground).child(view)));
  }

  previewPane(t, s, cx) {
    if (!s) return v_flex().flex_1().min_w(0).h_full().bg(t.background);
    this.ensurePreview(s, cx);
    const pv = this.previews.get(this.previewKey(s));
    const tool = TOOL[s.tool] ?? TOOL.claude;
    const live = this.liveByKey.get(s.key) ?? null;
    const archived = !live && this.arch.get(s.id);
    const ws = words(this.query).map(fold).filter((w) => w.length > 1);
    const busy = this.busy === s.key;
    const primary = live ? "Go to tab" : archived ? "Restore from archive" : "Resume";
    const meta = [tool.name, s.model, s.branch, (pv?.total ?? s.msgs) ? (pv?.total ?? s.msgs) + " messages" : null, s.last_ts ? "last " + clock(s.last_ts) : null].filter(Boolean).join("  ·  ");
    const msgs = pv?.messages ?? [];
    const kids = [];
    if (msgs.length && msgs[0].seq > 1) {
      kids.push(h_flex().id("earlier").flex_none().h(28).px(10).items_center().justify_center().rounded(7).text_size(12).text_color(t.muted).cursor_pointer()
        .hover((st) => st.bg(t.hover).text_color(t.foreground))
        .on_click((_e, cx) => this.loadEarlier(s, pv, cx))
        .child(pv.loadingEarlier ? "Loading…" : "Load earlier messages (" + (msgs[0].seq - 1) + ")"));
    }
    let focusIndex = -1;
    for (const m of msgs) {
      if (pv.focus && m.seq === pv.focus) focusIndex = kids.length;
      kids.push(this.message(t, s, m, ws, pv.focus));
    }
    if (pv?.messages && msgs.length && msgs[msgs.length - 1].seq < (pv.total ?? 0)) {
      kids.push(div().flex_none().px(4).text_size(11.5).text_color(t.dim).child((pv.total - msgs[msgs.length - 1].seq) + " later messages: open the session to see them"));
    }
    if (this.scrollPreview && pv?.messages) {
      this.prevScroll.scroll_to_item(focusIndex >= 0 ? focusIndex : Math.max(0, kids.length - 1));
      this.scrollPreview = false;
    }
    let bodyEl;
    if (!pv) bodyEl = div().p(16).text_size(12.5).text_color(t.dim).opacity(0.7).child("Loading conversation…");
    else if (pv.error) bodyEl = div().p(16).text_size(12.5).text_color(t.blocked).child(pv.error);
    else if (!msgs.length) bodyEl = div().p(16).text_size(12.5).text_color(t.dim).child("No messages were recorded in this session.");
    else bodyEl = v_flex().id("preview-scroll").absolute().inset_0().overflow_y_scroll().track_scroll(this.prevScroll).px(16).py(12).gap(10).children(kids);
    return v_flex().flex_1().min_w(0).h_full().bg(t.background)
      .child(v_flex().flex_none().px(18).pt(14).pb(12).gap(6).border_b(1).border_color(t.border)
        .child(h_flex().gap(10).items_center().min_w(0)
          .child(image(logoOf(tool, t)).size(16).flex_none())
          .child(div().flex_1().min_w(0).truncate().text_size(15).font_family(BOLD).font_semibold().text_color(t.foreground).child(s.title || s.id))
          .child(this.button(t, "copy-cmd", "Copy command", (cx) => this.copyCommand(s, cx)))
          .when(!live && !archived, (el) => el.child(this.button(t, "resume-bg", "In background", (cx) => this.doResume(s, false, cx), false, busy)))
          .child(this.button(t, "resume", [div().child(busy ? "Opening…" : primary), div().opacity(0.6).child("⏎")], (cx) => this.doResume(s, true, cx), true, busy)))
        .child(div().text_size(11.5).text_color(t.muted).truncate().child(meta))
        .child(h_flex().gap(6).items_center().min_w(0)
          .child(div().min_w(0).truncate().text_size(11.5).text_color(s.exists ? t.dim : t.working).child(short(s.cwd, this.home) + (s.exists ? "" : "  ·  this folder is gone; resume starts in " + short(this.root, this.home))))
          .when(Boolean(live), (el) => el.child(div().flex_none().text_size(11).text_color(t.ansi2 ?? "#3fae6a").child("● running in " + live)))))
      .child(div().flex_1().min_h(0).relative().child(bodyEl));
  }

  footer(t) {
    const hint = (k, v) => h_flex().gap(5).items_center().child(div().px(5).h(18).flex().items_center().rounded(4).bg(t.raised).text_size(10.5).text_color(t.muted).child(k)).child(div().text_size(11).text_color(t.dim).child(v));
    return h_flex().h(34).flex_none().px(18).gap(16).items_center().border_t(1).border_color(t.border)
      .child(hint("↑↓", "select"))
      .child(hint("⏎", "resume in a new tab"))
      .child(hint("⌥⏎", "in background"))
      .child(hint("⇥", "next tool"))
      .child(hint("⌘⇧C", "copy command"))
      .child(div().flex_1())
      .child(hint("esc", "close"));
  }

  render(cx) {
    const t = theme();
    const sp = this.space();
    const list = this.shown();
    const sel = this.selected(list);
    const counts = this.list?.counts;
    const tools = ["all", "claude", "codex", "agy"];
    const machine = this.machine();
    this.arch = archivedIndex(machine);
    this.liveByKey = new Map(Object.entries(this.live ?? {}).map(([a, k]) => [k, liveAddress({ key: k }, { [a]: k }, machine)]));
    return v_flex().id("sessions").track_focus(this.handle).size_full().bg(t.popover).text_color(t.foreground)
      .on_key_down((e, cx) => {
        const k = e.keystroke;
        if (k === "escape") { if (this.editingPath) { this.editingPath = false; this.focusSearch(); cx.notify(); } else this.dismiss(); }
        else if (this.editingPath) return;
        else if (k === "down") this.move(list, 1, cx);
        else if (k === "up") this.move(list, -1, cx);
        else if (k === "pagedown") this.move(list, 10, cx);
        else if (k === "pageup") this.move(list, -10, cx);
        else if (k === "alt-enter") this.resumeSelected(cx, false);
        else if (k === "cmd-shift-c") { if (sel) this.copyCommand(sel, cx); }
        else if (k === "tab" || k === "shift-tab") {
          const i = tools.indexOf(this.tool);
          this.setTool(tools[(i + (k === "tab" ? 1 : tools.length - 1)) % tools.length], cx);
        } else return;
        cx.stop_propagation();
      })
      .child(this.header(t, sp, counts))
      .when(this.editingPath, (el) => el.child(this.pathEditor(t)))
      .child(h_flex().h(52).flex_none().px(18).gap(12).items_center().border_b(1).border_color(t.border)
        .child(h_flex().flex_1().h(34).px(10).gap(8).items_center().rounded(9).border_1().border_color(this.editingPath ? t.border : t.accent).bg(t.background)
          .child(svg("mods/sessions/search.svg").size(15).flex_none().text_color(t.dim))
          .child(Input.new(this.input).flex_1().h_full().text_size(12.8).text_color(t.foreground)))
        .child(this.status(t, list)))
      .child(h_flex().flex_1().min_h(0)
        .child(this.listPane(t, list))
        .child(this.previewPane(t, sel, cx)))
      .child(this.footer(t));
  }
}
