#!/usr/bin/env python3
"""Sessions for the Herdr "sessions" mod: Claude Code, Codex and agy conversations under a folder.

  scanner.py list   '{"roots": [...], "sub": true, "live": [{"addr","pid","app"}], "budget": 0.8}'
  scanner.py search '{"roots": [...], "sub": true, "q": "words", "budget": 0.8}'
  scanner.py read   '{"key": "claude:<id>", "before": null, "limit": 40, "q": ""}'
  scanner.py around '{"key": "claude:<id>", "seq": 12, "before": 4, "limit": 40}'
  scanner.py live   '{"live": [...]}'

Prints one JSON object. Standard library only (runs on any machine through herdr-core).
Index: ~/.cache/herdr-sessions/index-v1.db (rebuilt from the sources when deleted).
Reads only: it never writes into ~/.claude, ~/.codex or ~/.gemini.
"""
import glob, json, os, re, sqlite3, subprocess, sys, time

HOME = os.path.expanduser("~")
DB_PATH = os.path.join(HOME, ".cache", "herdr-sessions", "index-v1.db")
CLAUDE = os.path.join(HOME, ".claude")
CODEX = os.path.join(HOME, ".codex")
AGY = os.path.join(HOME, ".gemini", "antigravity-cli")
MAX_BODY = 12000
SCHEMA = 7
MARK_A, MARK_B = "\u0002", "\u0003"


def now_ms():
    return int(time.time() * 1000)


def iso_ms(s):
    """ISO time (Z, +00:00, fractions, space instead of T) -> epoch ms, or None."""
    if not s:
        return None
    if isinstance(s, (int, float)):
        return int(s if s > 1e12 else s * 1000)
    try:
        from datetime import datetime, timezone
        t = str(s).strip().replace(" ", "T")
        if t.startswith("0001-"):
            return None
        if t.endswith("Z"):
            t = t[:-1] + "+00:00"
        # Python < 3.11 parses only 3 or 6 fraction digits; agy writes 1 to 9 of them.
        m = re.match(r"^(.*?)\.(\d+)(.*)$", t)
        if m:
            t = m.group(1) + "." + m.group(2)[:6].ljust(6, "0") + m.group(3)
        d = datetime.fromisoformat(t)
        if d.tzinfo is None:
            d = d.replace(tzinfo=timezone.utc)
        return int(d.timestamp() * 1000)
    except Exception:
        return None


def norm(p):
    if not p:
        return ""
    p = str(p)
    if p.startswith("file://"):
        from urllib.parse import unquote
        p = unquote(p[7:])
    p = p.rstrip("/") or "/"
    return p


def under(cwd, roots, sub):
    if not cwd:
        return None
    for r in roots:
        if cwd == r:
            return r
        if sub and cwd.startswith(r + "/" if r != "/" else "/"):
            return r
    return None


def clip(s, n):
    s = s or ""
    return s if len(s) <= n else s[:n] + "…"


def one_line(s, n=220):
    return clip(re.sub(r"\s+", " ", s or "").strip(), n)


# --- the index -----------------------------------------------------------------------------

def open_db():
    os.makedirs(os.path.dirname(DB_PATH), exist_ok=True)
    db = sqlite3.connect(DB_PATH, timeout=8)
    db.execute("pragma busy_timeout = 8000")
    try:
        db.execute("pragma journal_mode = wal")
    except sqlite3.OperationalError:
        pass
    db.execute("pragma synchronous = normal")
    ver = db.execute("pragma user_version").fetchone()[0]
    if ver != SCHEMA:
        db.executescript("drop table if exists sess; drop table if exists msg;")
        db.executescript("""
          create table sess(
            key text primary key, tool text, id text, path text, cwd text,
            title text, first text, last_user text, first_ts integer, last_ts integer,
            msgs integer default 0, model text, branch text, auto integer default 0, hidden integer default 0, agent integer,
            umsgs integer default 0, amsgs integer default 0,
            size integer default -1, mtime real default 0, off integer default 0, full integer default 0,
            extra text, seen integer default 0);
          create index sess_cwd on sess(cwd);
          create virtual table msg using fts5(key unindexed, seq unindexed, role unindexed, ts unindexed, tools unindexed, body,
            tokenize = 'unicode61 remove_diacritics 2', prefix = '2 3');
        """)
        db.execute("pragma user_version = %d" % SCHEMA)
        db.commit()
    return db


def get(db, key):
    cur = db.execute("select * from sess where key = ?", (key,))
    row = cur.fetchone()
    if not row:
        return None
    return dict(zip([c[0] for c in cur.description], row))


def put(db, rec):
    cols = ["key", "tool", "id", "path", "cwd", "title", "first", "last_user", "first_ts", "last_ts", "msgs", "model",
            "branch", "auto", "hidden", "size", "mtime", "off", "full", "extra", "seen", "agent", "umsgs", "amsgs"]
    db.execute("insert or replace into sess(%s) values (%s)" % (",".join(cols), ",".join("?" * len(cols))),
               [rec.get(c) for c in cols])


def drop_msgs(db, key):
    db.execute("delete from msg where key = ?", (key,))


def add_msg(db, rec, role, ts, body, tools):
    body = (body or "").strip()
    ag = 0
    if body.startswith(AG):
        body, ag = body[1:].strip(), 1
    if role == "user" and body:
        if rec.get("agent") is None:
            rec["agent"] = ag
        rec["umsgs"] = (rec.get("umsgs") or 0) + 1
        rec["amsgs"] = (rec.get("amsgs") or 0) + ag
    if not body and not tools:
        return
    seq = (rec.get("msgs") or 0) + 1
    rec["msgs"] = seq
    db.execute("insert into msg(key, seq, role, ts, tools, body) values (?,?,?,?,?,?)",
               (rec["key"], seq, role, ts or 0, json.dumps(tools[:16], ensure_ascii=False) if tools else "", clip(body, MAX_BODY)))
    if ts:
        rec["last_ts"] = max(rec.get("last_ts") or 0, ts)
        if not rec.get("first_ts"):
            rec["first_ts"] = ts
    if role == "user" and body:
        rec["last_user"] = one_line(body, 400)
        if not rec.get("first") and not BORING_FIRST.match(body):
            rec["first"] = one_line(body, 400)


# --- Claude Code -----------------------------------------------------------------------------

def claude_enc(path):
    return re.sub(r"[^A-Za-z0-9]", "-", path)


SKIP_USER = ("<local-command-caveat>", "<local-command-stdout>", "<local-command-stderr>", "[Request interrupted",
             "<task-notification>", "<bash-stdout>", "<bash-stderr>", "Caveat: The messages below")


HC_WRAP = re.compile(r"</?hc(?:\s[^>]*)?>")
HC_START = re.compile(r"\s*<hc[\s>]")
# Not a session's subject: a bare slash command, or Claude's summary after a compaction.
BORING_FIRST = re.compile(r"^\s*(/[\w:-]+\s*$|This session is being continued from a previous conversation)")
# Marks a user message that another agent sent (it came wrapped in <hc ...>). A session whose
# first message is one was started by an agent: it counts as automation.
AG = "\x01"


def fan_out(recs, window=3 * 3600000):
    """Sessions that opened with nearly the same prompt (digits aside), three or more of them
    within three hours: workers an orchestrator started."""
    groups = {}
    for r in recs:
        k = re.sub(r"[\d\s]+", " ", (r.get("first") or "").lower())[:24].strip()
        if len(k) >= 16 and r.get("first_ts"):
            groups.setdefault(k, []).append(r)
    out = []
    for g in groups.values():
        if len(g) < 3:
            continue
        g.sort(key=lambda r: r["first_ts"])
        ts = [r["first_ts"] for r in g]
        for i, r in enumerate(g):
            near = sum(1 for t in ts if abs(t - ts[i]) <= window)
            if near >= 3:
                out.append(r)
    return out


def agent_driven(r):
    """Started by another agent (its first message came wrapped in <hc>), or nobody but agents
    wrote to it after the opening prompt (a worker launched with a prompt)."""
    if r.get("agent"):
        return True
    u, a = r.get("umsgs") or 0, r.get("amsgs") or 0
    return u >= 2 and a >= u - 1


def from_agent(s):
    return bool(HC_START.match(s or ""))


PASTE_TAG = re.compile(r"</?pasted_content(?:\s[^>]*)?>")


def unwrap_hc(s):
    s = (s or "").strip()
    ag = from_agent(s)
    s = PASTE_TAG.sub("", HC_WRAP.sub("", s)).strip()
    return (AG + s) if (ag and s) else s


def claude_user_text(raw):
    s = re.sub(r"<system-reminder>.*?</system-reminder>", "", raw or "", flags=re.S)
    t = claude_user_clean(s)
    return (AG + t) if (t and from_agent(s)) else t


def claude_user_clean(s):
    s = PASTE_TAG.sub("", HC_WRAP.sub("", s)).strip()
    if not s or s.startswith(SKIP_USER):
        return ""
    m = re.search(r"<command-name>(.*?)</command-name>", s, re.S)
    if m:
        cmd = m.group(1).strip()
        a = re.search(r"<command-args>(.*?)</command-args>", s, re.S)
        args = a.group(1).strip() if a else ""
        return (cmd + " " + args).strip()
    m = re.search(r"<bash-input>(.*?)</bash-input>", s, re.S)
    if m:
        return "! " + m.group(1).strip()
    return s


def tool_hint(name, inp):
    hint = ""
    if isinstance(inp, dict):
        for k in ("description", "command", "file_path", "path", "pattern", "query", "url", "prompt", "code"):
            v = inp.get(k)
            if v:
                hint = str(v).strip().splitlines()[0][:80] if str(v).strip() else ""
                break
    return (name + ": " + hint) if hint else name


def claude_files(roots, sub):
    base = os.path.join(CLAUDE, "projects")
    try:
        dirs = os.listdir(base)
    except OSError:
        return []
    want = [claude_enc(r) for r in roots]
    out = []
    for d in dirs:
        if not any(d == w or (sub and d.startswith(w + "-")) for w in want):
            continue
        for p in glob.glob(os.path.join(base, d, "*.jsonl")):
            out.append(p)
    return out


def claude_quick(rec, path, size):
    """Title, folder and times from the start and end of the file, without reading it all."""
    with open(path, "rb") as f:
        head = f.read(262144)
        tail = b""
        n = 262144
        while True:
            start = max(0, size - n)
            f.seek(start)
            tail = f.read(size - start)
            if start == 0 or (b'"type":"user"' in tail and b'"timestamp"' in tail) or n >= 8 * 1048576:
                break
            n *= 4
    for line in head.split(b"\n"):
        if not line.strip():
            continue
        try:
            o = json.loads(line)
        except Exception:
            continue
        if o.get("cwd") and not rec.get("cwd"):
            rec["cwd"] = norm(o["cwd"])
        if o.get("entrypoint") and rec.get("_entry") is None:
            rec["_entry"] = o["entrypoint"]
        if o.get("gitBranch") and not rec.get("branch"):
            rec["branch"] = o["gitBranch"]
        if o.get("type") == "user" and not o.get("isMeta") and not o.get("isSidechain") and not rec.get("first"):
            t = claude_text(o, "user")[0]
            if t:
                if rec.get("agent") is None:
                    rec["agent"] = 1 if t.startswith(AG) else 0
                t = t.lstrip(AG)
                if BORING_FIRST.match(t):
                    continue
                rec["first"] = one_line(t, 400)
                rec["first_ts"] = iso_ms(o.get("timestamp"))
    title = None
    for line in reversed(tail.split(b"\n")):
        if not line.strip():
            continue
        if not (b'"custom-title"' in line or b'"ai-title"' in line or b'"last-prompt"' in line or b'"timestamp"' in line
                or b'"summary"' in line):
            continue
        try:
            o = json.loads(line)
        except Exception:
            continue
        t = o.get("type")
        if t == "custom-title" and o.get("customTitle") and not rec.get("_custom"):
            rec["_custom"] = o["customTitle"]
        elif t == "ai-title" and o.get("aiTitle") and not title:
            title = o["aiTitle"]
        elif t == "summary" and o.get("summary") and not title:
            title = o["summary"]
        elif t == "last-prompt" and o.get("lastPrompt") and not rec.get("last_user"):
            rec["last_user"] = one_line(claude_user_text(o["lastPrompt"]), 400)
        elif t in ("user", "assistant") and not o.get("isSidechain") and not rec.get("last_ts"):
            rec["last_ts"] = iso_ms(o.get("timestamp"))
            if t == "assistant" and (o.get("message") or {}).get("model") and not rec.get("model"):
                rec["model"] = o["message"]["model"]
    rec["title"] = rec.get("_custom") or title or rec.get("title")
    if not rec.get("last_ts"):
        rec["last_ts"] = int(os.path.getmtime(path) * 1000)


def claude_text(o, role):
    c = (o.get("message") or {}).get("content")
    texts, tools = [], []
    if isinstance(c, str):
        t = claude_user_text(c) if role == "user" else c.strip()
        if t:
            texts.append(t)
    elif isinstance(c, list):
        for b in c:
            if not isinstance(b, dict):
                continue
            bt = b.get("type")
            if bt == "text" and b.get("text"):
                t = claude_user_text(b["text"]) if role == "user" else b["text"].strip()
                if t:
                    texts.append(t)
            elif bt == "tool_use":
                tools.append(tool_hint(b.get("name") or "tool", b.get("input")))
    texts = texts[:1] + [t.lstrip(AG) for t in texts[1:]]
    return "\n\n".join(texts).strip(), tools


def claude_full(db, rec, path, deadline=None):
    """Reads the file from where the index stopped; appends its messages. True when it reached the end."""
    off = rec.get("off") or 0
    pend = None  # an assistant turn being collected
    done = True
    n = 0
    with open(path, "rb") as f:
        f.seek(off)
        pos = off
        for line in f:
            if not line.endswith(b"\n"):
                break  # half-written line: next time
            n += 1
            if deadline and n % 256 == 0 and time.time() > deadline:
                done = False
                break
            pos += len(line)
            if not (b'"type":"user"' in line or b'"type":"assistant"' in line or b'"custom-title"' in line
                    or b'"ai-title"' in line or b'"summary"' in line):
                continue
            try:
                o = json.loads(line)
            except Exception:
                continue
            t = o.get("type")
            if t == "custom-title" and o.get("customTitle"):
                rec["_custom"] = o["customTitle"]
                continue
            if t == "ai-title" and o.get("aiTitle"):
                rec["_ai"] = o["aiTitle"]
                continue
            if t == "summary" and o.get("summary"):
                rec["_ai"] = rec.get("_ai") or o["summary"]
                continue
            if t not in ("user", "assistant") or o.get("isSidechain"):
                continue
            if o.get("cwd") and not rec.get("cwd"):
                rec["cwd"] = norm(o["cwd"])
            if o.get("entrypoint") and rec.get("_entry") is None:
                rec["_entry"] = o["entrypoint"]
            if o.get("gitBranch"):
                rec["branch"] = o["gitBranch"]
            ts = iso_ms(o.get("timestamp"))
            if t == "assistant":
                if (o.get("message") or {}).get("model") and not str(o["message"]["model"]).startswith("<"):
                    rec["model"] = o["message"]["model"]
                text, tools = claude_text(o, "assistant")
                if not text and not tools:
                    continue
                if pend is None:
                    pend = {"ts": ts, "text": [], "tools": []}
                if text:
                    pend["text"].append(text)
                pend["tools"] += tools
                pend["ts"] = ts or pend["ts"]
                continue
            if o.get("isMeta"):
                continue
            text, _ = claude_text(o, "user")
            if not text:
                if ts:
                    rec["last_ts"] = max(rec.get("last_ts") or 0, ts)
                continue
            if pend:
                add_msg(db, rec, "assistant", pend["ts"], "\n\n".join(pend["text"]), pend["tools"])
                pend = None
            add_msg(db, rec, "user", ts, text, [])
    if pend:
        add_msg(db, rec, "assistant", pend["ts"], "\n\n".join(pend["text"]), pend["tools"])
    rec["off"] = pos
    rec["title"] = rec.get("_custom") or rec.get("_ai") or rec.get("title")
    return done


def fresh(key, tool, sid, path):
    return {"key": key, "tool": tool, "id": sid, "path": path, "msgs": 0, "off": 0, "full": 0}


def resume_rec(db, rec, key, tool, sid, path, size):
    """The record to continue, or a fresh one when the file moved or was rewritten."""
    if not rec or rec["path"] != path or (size < (rec.get("off") or 0) and not path.endswith(".zst")):
        drop_msgs(db, key)
        return fresh(key, tool, sid, path)
    return rec


def unpack(rec):
    extra = json.loads(rec["extra"]) if rec.get("extra") else {}
    for k in ("custom", "ai", "entry"):
        if extra.get(k) is not None:
            rec["_" + k] = extra[k]


def pack(rec, **more):
    keep = {"custom": rec.get("_custom"), "ai": rec.get("_ai"), "entry": rec.get("_entry")}
    keep.update(more)
    rec["extra"] = json.dumps(keep)
    for k in [k for k in rec if k.startswith("_")]:
        rec.pop(k)


def claude_sync(db, roots, sub, deadline, seen):
    out = []
    for p in claude_files(roots, sub):
        try:
            st = os.stat(p)
        except OSError:
            continue
        sid = os.path.basename(p)[:-6]
        key = "claude:" + sid
        old = get(db, key)
        if old and old["path"] == p and old["size"] == st.st_size and (old.get("full") or time.time() >= deadline):
            db.execute("update sess set seen = ? where key = ?", (seen, key))
            out.append(old)
            continue
        rec = resume_rec(db, old, key, "claude", sid, p, st.st_size)
        unpack(rec)
        rec.update({"size": st.st_size, "mtime": st.st_mtime, "seen": seen})
        try:
            if time.time() < deadline:
                rec["full"] = 1 if claude_full(db, rec, p, deadline) else 0
            elif not rec.get("off"):
                claude_quick(rec, p, st.st_size)
        except OSError:
            continue
        rec["auto"] = 1 if str(rec.get("_entry") or "").startswith("sdk") else 0
        if not rec.get("last_ts"):
            rec["last_ts"] = int(st.st_mtime * 1000)
        pack(rec)
        put(db, rec)
        out.append(rec)
    return out


# --- Codex -------------------------------------------------------------------------------------

def ro(path):
    """Read-only. A WAL database with no -wal/-shm next to it (its app is closed) won't open
    read-only on older SQLite builds (macOS's /usr/bin/python3): then open it as immutable,
    which is safe exactly then, with no writer around."""
    from urllib.parse import quote
    uri = "file:" + quote(path)
    try:
        c = sqlite3.connect(uri + "?mode=ro", uri=True, timeout=3)
        c.execute("select 1 from sqlite_master limit 1").fetchall()
        return c
    except sqlite3.OperationalError:
        return sqlite3.connect(uri + "?mode=ro&immutable=1", uri=True, timeout=3)


_ZSTD = None


def zstd_ok():
    """Can archived Codex chats (.jsonl.zst) be read here: Python 3.14+ or a zstd binary."""
    global _ZSTD
    if _ZSTD is None:
        try:
            from compression import zstd  # noqa: F401
            _ZSTD = True
        except ImportError:
            import shutil
            _ZSTD = shutil.which("zstd") is not None
    return _ZSTD


def codex_threads(roots, sub):
    p = os.path.join(CODEX, "state_5.sqlite")
    if not os.path.exists(p):
        cands = sorted(glob.glob(os.path.join(CODEX, "state_*.sqlite")))
        if not cands:
            return []
        p = cands[-1]
    try:
        c = ro(p)
        cols = [r[1] for r in c.execute("pragma table_info(threads)")]
        want = ["id", "rollout_path", "cwd", "title", "name", "first_user_message", "updated_at_ms", "updated_at",
                "created_at_ms", "created_at", "source", "thread_source", "originator", "model", "git_branch", "archived",
                "agent_path"]
        have = [w for w in want if w in cols]
        rows = c.execute("select %s from threads" % ",".join(have)).fetchall()
        c.close()
    except Exception as e:
        sys.stderr.write("codex: %s: %r\n" % (p, e))
        return []
    out = []
    for r in rows:
        d = dict(zip(have, r))
        cwd = norm(d.get("cwd"))
        if not under(cwd, roots, sub):
            continue
        out.append(d)
    return out


def open_at(path, off):
    """A binary file positioned at off; .zst files (Codex archives) are decompressed whole."""
    if path.endswith(".zst"):
        import io
        data = None
        try:
            from compression import zstd  # Python 3.14+
            with open(path, "rb") as f:
                data = zstd.decompress(f.read())
        except ImportError:
            if not zstd_ok():
                raise OSError("This archived Codex chat is zstd-compressed. Install zstd (or Python 3.14+) on this machine to read it.")
            try:
                data = subprocess.run(["zstd", "-dcq", path], capture_output=True, timeout=60).stdout
            except Exception:
                data = b""
        b = io.BytesIO(data or b"")
        b.seek(off)
        return b
    f = open(path, "rb")
    f.seek(off)
    return f


def codex_full(db, rec, path, deadline=None):
    off = rec.get("off") or 0
    tools = []
    pend = None
    done = True
    n = 0
    with open_at(path, off) as f:
        pos = off
        for line in f:
            if not line.endswith(b"\n"):
                break
            n += 1
            if deadline and n % 256 == 0 and time.time() > deadline:
                done = False
                break
            pos += len(line)
            if b'"event_msg"' not in line and b'"function_call"' not in line and b'"custom_tool_call"' not in line:
                continue
            try:
                o = json.loads(line)
            except Exception:
                continue
            pl = o.get("payload") or {}
            ts = iso_ms(o.get("timestamp"))
            role, text = None, None
            if o.get("type") == "event_msg":
                t = pl.get("type")
                if t == "item_completed":
                    it = pl.get("item") or {}
                    it_t = it.get("type")
                    if it_t in ("UserMessage", "AgentMessage"):
                        role = "user" if it_t == "UserMessage" else "assistant"
                        text = "\n".join(x.get("text", "") for x in it.get("content") or [] if isinstance(x, dict)).strip()
                        if role == "user":
                            text = unwrap_hc(text)
                    elif it_t == "CommandExecution":
                        cmd = it.get("command")
                        cmd = cmd[-1] if isinstance(cmd, list) and cmd else cmd
                        tools.append("exec: " + one_line(str(cmd or ""), 80))
                    elif it_t == "FileChange":
                        tools.append("edit: " + ", ".join(os.path.basename(k) for k in (it.get("changes") or {}))[:80])
                    elif it_t == "McpToolCall":
                        tools.append("%s.%s" % (it.get("server") or "mcp", it.get("tool") or ""))
                elif t in ("user_message", "agent_message"):
                    role = "user" if t == "user_message" else "assistant"
                    text = (pl.get("message") or "").strip()
                    if role == "user":
                        text = unwrap_hc(text)
            elif o.get("type") == "response_item" and pl.get("type") in ("function_call", "custom_tool_call"):
                if not rec.get("_events"):
                    tools.append(pl.get("name") or "tool")
            if not role:
                continue
            rec["_events"] = 1
            if not text:
                continue
            if role == "assistant":
                if pend is None:
                    pend = {"ts": ts, "text": [], "tools": []}
                pend["text"].append(text)
                pend["tools"] += tools
                tools = []
                pend["ts"] = ts or pend["ts"]
                continue
            if pend:
                add_msg(db, rec, "assistant", pend["ts"], "\n\n".join(pend["text"]), pend["tools"] + tools)
                pend, tools = None, []
            add_msg(db, rec, "user", ts, text, [])
    if pend:
        add_msg(db, rec, "assistant", pend["ts"], "\n\n".join(pend["text"]), pend["tools"] + tools)
    rec["off"] = pos
    return done


def codex_sync(db, roots, sub, deadline, seen):
    out = []
    for d in codex_threads(roots, sub):
        p = d.get("rollout_path") or ""
        if not p or not os.path.exists(p):
            continue
        try:
            st = os.stat(p)
        except OSError:
            continue
        key = "codex:" + d["id"]
        src = str(d.get("source") or "")
        hidden = 1 if (d.get("thread_source") == "subagent" or d.get("agent_path") or src.startswith("{")) else 0
        # Non-interactive starts: `codex exec`, Codex driven from Claude Code, or a wrapper script.
        auto = 1 if (src == "exec" or d.get("originator") in ("codex_exec", "Claude Code", "swap")) else 0
        meta = {
            "cwd": norm(d.get("cwd")),
            "title": d.get("name") or d.get("title") or None,
            "model": d.get("model"),
            "branch": d.get("git_branch"),
            "auto": auto,
            "hidden": hidden,
            "extra": json.dumps({"archived": bool(d.get("archived")), "originator": d.get("originator")}),
        }
        last = d.get("updated_at_ms") or ((d.get("updated_at") or 0) * 1000) or int(st.st_mtime * 1000)
        old = get(db, key)
        # off == -1: an archived .zst chat seen while nothing here could decompress it; retry once it can.
        stuck = old and old.get("off") == -1 and p.endswith(".zst") and zstd_ok()
        if old and not stuck and old["path"] == p and old["size"] == st.st_size and (old.get("full") or hidden or time.time() >= deadline):
            old.update(meta)
            old["last_ts"] = max(last, old.get("last_ts") or 0)
            old["seen"] = seen
            put(db, old)
            out.append(old)
            continue
        rec = resume_rec(db, old, key, "codex", d["id"], p, st.st_size)
        if not rec.get("first"):
            fu = d.get("first_user_message") or ""
            if fu and rec.get("agent") is None:
                rec["agent"] = 1 if from_agent(fu) else 0
            rec["first"] = one_line(HC_WRAP.sub("", fu), 400) or None
            rec["first_ts"] = d.get("created_at_ms") or ((d.get("created_at") or 0) * 1000) or None
        rec.update({"size": st.st_size, "mtime": st.st_mtime, "seen": seen})
        if stuck:
            rec["off"] = 0
        if not hidden and p.endswith(".zst") and not zstd_ok():
            rec["full"], rec["off"] = 1, -1  # nothing to read with; not pending forever
        elif not hidden and time.time() < deadline:
            try:
                rec["full"] = 1 if codex_full(db, rec, p, deadline) else 0
            except OSError:
                pass
        rec.update(meta)
        rec["last_ts"] = max(last, rec.get("last_ts") or 0)
        rec["last_user"] = rec.get("last_user") or rec.get("first")
        rec.pop("_events", None)
        put(db, rec)
        out.append(rec)
    return out


# --- agy (Antigravity CLI) -------------------------------------------------------------------------

AGY_TAGS = re.compile(r"<(ADDITIONAL_METADATA|user_information|USER_SETTINGS_CHANGE|EPHEMERAL_MESSAGE)>.*?</\1>", re.S | re.I)


def agy_user_text(s):
    m = re.search(r"<USER_REQUEST>\s*(.*?)\s*</USER_REQUEST>", s or "", re.S | re.I)
    t = m.group(1) if m else (s or "")
    return unwrap_hc(AGY_TAGS.sub("", t))


def agy_rows(roots, sub):
    p = os.path.join(AGY, "conversation_summaries.db")
    if not os.path.exists(p):
        return []
    try:
        c = ro(p)
        rows = c.execute("select conversation_id, title, preview, step_count, last_modified_time, workspace_uris, "
                         "nesting_depth, last_user_input_time from conversation_summaries").fetchall()
        c.close()
    except Exception as e:
        sys.stderr.write("agy: %s: %r\n" % (p, e))
        return []
    out = []
    for cid, title, preview, steps, lmt, uris, depth, lui in rows:
        try:
            ws = [norm(u) for u in json.loads(uris or "[]")]
        except Exception:
            ws = []
        cwd = next((w for w in ws if under(w, roots, sub)), None)
        if not cwd:
            continue
        out.append({"id": cid, "title": title, "preview": preview, "steps": steps or 0, "last": iso_ms(lmt),
                    "lui": iso_ms(lui), "cwd": cwd, "depth": depth or 0})
    return out


def agy_full(db, rec, path, deadline=None):
    off = rec.get("off") or 0
    pend = None
    done = True
    n = 0
    with open(path, "rb") as f:
        f.seek(off)
        pos = off
        for line in f:
            if not line.endswith(b"\n"):
                break
            n += 1
            if deadline and n % 256 == 0 and time.time() > deadline:
                done = False
                break
            pos += len(line)
            if b'"USER_INPUT"' not in line and b'"PLANNER_RESPONSE"' not in line:
                continue
            try:
                o = json.loads(line)
            except Exception:
                continue
            ts = iso_ms(o.get("created_at"))
            if o.get("type") == "USER_INPUT":
                text = agy_user_text(o.get("content") or "")
                if not text:
                    continue
                if pend:
                    add_msg(db, rec, "assistant", pend["ts"], "\n\n".join(pend["text"]), pend["tools"])
                    pend = None
                add_msg(db, rec, "user", ts, text, [])
                continue
            if o.get("model") and not rec.get("model"):
                rec["model"] = o["model"]
            text = (o.get("content") or "").strip()
            tools = [tool_hint(t.get("name") or "tool", t.get("args")) for t in (o.get("tool_calls") or []) if isinstance(t, dict)]
            if not text and not tools:
                continue
            if pend is None:
                pend = {"ts": ts, "text": [], "tools": []}
            if text:
                pend["text"].append(text)
            pend["tools"] += tools
            pend["ts"] = ts or pend["ts"]
    if pend:
        add_msg(db, rec, "assistant", pend["ts"], "\n\n".join(pend["text"]), pend["tools"])
    rec["off"] = pos
    return done


def agy_sync(db, roots, sub, deadline, seen):
    out = []
    for d in agy_rows(roots, sub):
        if d["depth"] > 0 or (not d["title"] and not d["preview"] and not d["steps"]):
            continue
        key = "agy:" + d["id"]
        p = os.path.join(AGY, "brain", d["id"], ".system_generated", "logs", "transcript.jsonl")
        try:
            st = os.stat(p)
            size, mtime = st.st_size, st.st_mtime
        except OSError:
            size, mtime, p = 0, 0, ""
        meta = {"cwd": d["cwd"], "title": d["title"] or one_line(d["preview"], 120) or None, "auto": 0, "hidden": 0}
        last = d["last"] or d["lui"] or int(mtime * 1000) or None
        old = get(db, key)
        if old and old["path"] == p and old["size"] == size and (old.get("full") or not p or time.time() >= deadline):
            old.update(meta)
            old["last_ts"] = max(last or 0, old.get("last_ts") or 0) or None
            old["seen"] = seen
            if not p:
                old["full"] = 1
            put(db, old)
            out.append(old)
            continue
        rec = resume_rec(db, old, key, "agy", d["id"], p, size)
        rec.update({"size": size, "mtime": mtime, "seen": seen})
        if not p:
            rec["full"] = 1
        elif time.time() < deadline:
            try:
                rec["full"] = 1 if agy_full(db, rec, p, deadline) else 0
            except OSError:
                pass
        rec.update(meta)
        rec["last_ts"] = max(last or 0, rec.get("last_ts") or 0) or None
        if not rec.get("last_user"):
            rec["last_user"] = one_line(d["preview"], 400) or None
        put(db, rec)
        out.append(rec)
    return out


# --- which live terminal runs which session ----------------------------------------------------------

def run_out(*a):
    try:
        return subprocess.run(a, capture_output=True, text=True, timeout=10).stdout
    except Exception:
        return ""


def argv_session(app, argv):
    """The session an agent was started with, from its command line."""
    a = [str(x) for x in argv or []]
    for i, x in enumerate(a):
        nxt = a[i + 1] if i + 1 < len(a) else ""
        if app.startswith("claude") and x in ("--resume", "-r", "--session-id") and re.match(r"^[0-9a-f-]{36}$", nxt):
            return "claude:" + nxt
        if app in ("antigravity", "agy"):
            m = re.match(r"^--(?:conversation|resume)=([0-9a-f-]{36})$", x)
            if m:
                return "agy:" + m.group(1)
            if x in ("--conversation", "--resume", "-r") and re.match(r"^[0-9a-f-]{36}$", nxt):
                return "agy:" + nxt
        if app == "codex" and x == "resume" and re.match(r"^[0-9a-f-]{36}$", nxt):
            return "codex:" + nxt
    return None


AGENT_APPS = ("claude-code", "codex", "antigravity")


def live_auto(roots):
    """This machine's live agent terminals under the roots -> {local address: session key}."""
    try:
        ls = json.loads(run_out("hc", "ls", "--json") or "{}")
    except Exception:
        return {}
    found = []
    for t in ls.get("terminals") or []:
        addr = t.get("address") or ""
        if "/" in addr or t.get("state") != "live" or t.get("agent") not in AGENT_APPS:
            continue
        if roots and not under(norm(t.get("cwd")), roots, True):
            continue
        try:
            g = json.loads(run_out("hc", "get", addr, "--json") or "{}")
        except Exception:
            continue
        fg = g.get("foreground") or {}
        found.append({"addr": addr, "pid": fg.get("pid") or g.get("pid"), "app": t.get("agent"), "argv": fg.get("argv") or g.get("argv")})
    return live_sessions(found)


def live_sessions(live):
    """[{addr, pid, app, argv}] -> {addr: key}: which session each live agent terminal is in."""
    res = {}
    for t in live or []:
        addr, pid, app = t.get("addr"), t.get("pid"), str(t.get("app") or "")
        try:
            pid = int(pid)
        except Exception:
            pid = 0
        guess = argv_session(app, t.get("argv"))
        if guess:
            res[addr] = guess
        if not pid:
            continue
        if app.startswith("claude"):
            try:
                with open(os.path.join(CLAUDE, "sessions", "%d.json" % pid)) as f:
                    sid = json.load(f).get("sessionId")
                if sid:
                    res[addr] = "claude:" + sid
            except Exception:
                pass
        elif app == "codex":
            kids = run_out("pgrep", "-P", str(pid)).split()
            cond = " or ".join("process_uuid like 'pid:%s:%%'" % p for p in [str(pid)] + kids if p.isdigit())
            logs = os.path.join(CODEX, "logs_2.sqlite")
            if cond and os.path.exists(logs):
                try:
                    c = ro(logs)
                    r = c.execute("select thread_id from logs where (%s) and thread_id is not null order by id desc limit 1" % cond).fetchone()
                    c.close()
                    if r and r[0]:
                        res[addr] = "codex:" + r[0]
                except Exception:
                    pass
        elif app in ("antigravity", "agy"):
            lp = None
            fd = "/proc/%d/fd" % pid
            if os.path.isdir(fd):
                for n in os.listdir(fd):
                    try:
                        l = os.readlink(os.path.join(fd, n))
                    except OSError:
                        continue
                    if re.search(r"/cli-[^/]*\.log$", l):
                        lp = l
                        break
            else:
                for l in run_out("lsof", "-a", "-n", "-P", "-p", str(pid), "-Fn").split("\n"):
                    if re.search(r"/cli-[^/]*\.log$", l):
                        lp = l[1:]
                        break
            if lp:
                try:
                    size = os.path.getsize(lp)
                    with open(lp, errors="ignore") as f:
                        f.seek(max(0, size - 3000000))
                        ids = re.findall(r"(?:Streaming|Resuming) conversation ([0-9a-f-]{36})|Created conversation ([0-9a-f-]{36})", f.read())
                    seq = [a or b for a, b in ids]
                    if seq:
                        res[addr] = "agy:" + seq[-1]
                except OSError:
                    pass
    return res


# --- commands ------------------------------------------------------------------------------------------

def roots_of(a):
    out = []
    for r in a.get("roots") or []:
        r = norm(os.path.expanduser(r))
        if not r:
            continue
        for x in (r, norm(os.path.realpath(r))):
            if x not in out:
                out.append(x)
    return out


TAGS = re.compile(r"</?[A-Za-z_][\w:-]*(?:\s[^>]*)?>")


def nice_title(rec):
    t = rec.get("title") or rec.get("first") or ""
    if "<" in t:
        t = TAGS.sub(" ", t)
    t = one_line(t, 120)
    return t or None


def public(rec, roots):
    cwd = rec.get("cwd") or ""
    base = next((r for r in roots if cwd == r or cwd.startswith(r.rstrip("/") + "/")), None)
    rel = "" if not base or cwd == base else cwd[len(base.rstrip("/")) + 1:]
    extra = json.loads(rec["extra"]) if rec.get("extra") else {}
    return {
        "key": rec["key"], "tool": rec["tool"], "id": rec["id"], "title": nice_title(rec),
        "cwd": cwd, "rel": rel, "last_ts": rec.get("last_ts"), "first_ts": rec.get("first_ts"), "msgs": rec.get("msgs") or 0,
        "model": rec.get("model"), "branch": rec.get("branch"), "auto": bool(rec.get("auto")),
        "last_user": clip(rec.get("last_user") or rec.get("first") or "", 200), "full": bool(rec.get("full")),
        "exists": bool(cwd) and os.path.isdir(cwd), "archived": bool(extra.get("archived")),
    }


def sync(a):
    roots = roots_of(a)
    sub = a.get("sub", True)
    if not roots:
        return None, [], roots
    db = open_db()
    deadline = time.time() + float(a.get("budget", 0.8))
    seen = now_ms()
    recs = []
    for fn in (claude_sync, codex_sync, agy_sync):
        try:
            recs += fn(db, roots, sub, deadline, seen)
        except Exception as e:  # one broken source must not hide the others
            sys.stderr.write("%s: %r\n" % (fn.__name__, e))
        db.commit()
    # Driven by other agents: automation too. So is a fan-out: three or more sessions that
    # opened with the same prompt (workers an orchestrator started).
    for r in recs:
        if agent_driven(r):
            r["auto"] = 1
    for r in fan_out(recs):
        r["auto"] = 1
    recs = [r for r in recs if not r.get("hidden") and under(r.get("cwd") or "", roots, sub)
            and (r.get("msgs") or r.get("title") or r.get("first") or r.get("last_user"))]
    return db, recs, roots


def counts(recs):
    c = {"all": 0, "claude": 0, "codex": 0, "agy": 0, "auto": 0}
    for r in recs:
        if r.get("auto"):
            c["auto"] += 1
            continue
        c["all"] += 1
        c[r["tool"]] = c.get(r["tool"], 0) + 1
    return c


def visible(recs, a):
    tools = a.get("tools")
    return [r for r in recs if (a.get("auto") or not r.get("auto")) and (not tools or r["tool"] in tools)]


def cmd_list(a):
    t0 = time.time()
    db, recs, roots = sync(a)
    recs.sort(key=lambda r: r.get("last_ts") or 0, reverse=True)
    pending = sum(1 for r in recs if not r.get("full"))
    shown = visible(recs, a)
    limit = int(a.get("limit") or 3000)
    return {"sessions": [public(r, roots) for r in shown[:limit]], "total": len(shown), "counts": counts(recs),
            "pending": pending, "roots": roots, "live": live_auto(roots) if a.get("live") else {}, "ms": int((time.time() - t0) * 1000)}


def fold(s):
    import unicodedata
    s = unicodedata.normalize("NFKD", (s or "").lower().replace("ı", "i"))
    return "".join(ch for ch in s if not unicodedata.combining(ch))


def parse_query(q):
    q = (q or "").strip()
    role = None
    m = re.match(r"^(you|me|user|ai|claude|codex|agy|assistant):\s*(.*)$", q, re.I | re.S)
    if m:
        role = "user" if m.group(1).lower() in ("you", "me", "user") else "assistant"
        q = m.group(2)
    terms = []
    for ph, w in re.findall(r'"([^"]+)"|(\S+)', q):
        if ph:
            terms.append(("phrase", ph))
        elif w:
            terms.append(("word", w))
    return role, terms


def fts_query(terms):
    parts = []
    for kind, t in terms:
        toks = re.findall(r"[\w]+", t, re.U)
        if not toks:
            continue
        if kind == "phrase":
            parts.append('"' + " ".join(toks) + '"')
        else:
            parts.extend('"%s"*' % x for x in toks)
    return " ".join(parts)


def cmd_search(a):
    t0 = time.time()
    db, recs, roots = sync(a)
    role, terms = parse_query(a.get("q"))
    by_key = {r["key"]: r for r in recs}
    hits = {}
    fq = fts_query(terms)
    if fq and by_key:
        keys = list(by_key)
        try:
            for i in range(0, len(keys), 400):
                chunk = keys[i:i + 400]
                sql = ("select key, seq, role, snippet(msg, 5, ?, ?, '…', 16) from msg where msg match ? and key in (%s)"
                       % ",".join("?" * len(chunk)))
                params = [MARK_A, MARK_B, fq] + chunk
                if role:
                    sql += " and role = ?"
                    params.append(role)
                sql += " order by key, seq desc"
                for key, seq, r, snip in db.execute(sql, params):
                    h = hits.setdefault(key, {"n": 0, "seq": seq, "snippet": snip, "role": r})
                    h["n"] += 1
        except sqlite3.OperationalError as e:
            sys.stderr.write("fts: %r\n" % e)
    words = [fold(t) for _, t in terms]
    out = []
    all_recs = recs
    recs = visible(recs, a)
    for r in recs:
        h = hits.get(r["key"])
        meta = " ".join(str(r.get(k) or "") for k in ("title", "cwd", "branch", "model", "id", "first", "last_user", "tool"))
        meta_hit = bool(words) and not role and all(w in fold(meta) for w in words)
        if not h and not meta_hit:
            continue
        p = public(r, roots)
        if h:
            p.update({"hits": h["n"], "hit_seq": h["seq"], "snippet": h["snippet"], "hit_role": h["role"]})
        else:
            p.update({"hits": 0, "meta_hit": True})
        out.append(p)
    out.sort(key=lambda r: r.get("last_ts") or 0, reverse=True)
    pending = sum(1 for r in all_recs if not r.get("full"))
    return {"sessions": out[:int(a.get("limit") or 3000)], "total": len(out), "counts": counts(all_recs), "pending": pending,
            "roots": roots, "q": a.get("q"), "ms": int((time.time() - t0) * 1000)}


def cmd_read(a):
    key = a.get("key") or ""
    db = open_db()
    rec = get(db, key)
    if not rec and a.get("cwd"):  # a caller that knows the folder (the archive): index it first
        sync({"roots": [a["cwd"]], "sub": False, "budget": float(a.get("budget") or 4)})
        rec = get(db, key)
    if not rec:
        return {"error": "not indexed", "key": key}
    tool, path = rec["tool"], rec["path"]
    if rec.get("off") == -1 and (path or "").endswith(".zst"):
        if not zstd_ok():
            return {"error": "This archived Codex chat is zstd-compressed. Install zstd (or Python 3.14+) on this machine to read it.", "key": key}
        rec["off"], rec["full"] = 0, 0
    try:
        size = os.path.getsize(path) if path else 0
    except OSError:
        size = 0
    if path and (not rec.get("full") or size != rec.get("size")):
        rec = resume_rec(db, rec, key, tool, rec["id"], path, size)
        unpack(rec)
        fn = {"claude": claude_full, "codex": codex_full, "agy": agy_full}[tool]
        try:
            fn(db, rec, path, None)
            rec["full"] = 1
            rec["size"] = size
        except OSError as e:
            return {"error": str(e), "key": key}
        if tool == "claude":
            pack(rec)
        else:
            for k in [k for k in rec if k.startswith("_")]:
                rec.pop(k)
        put(db, rec)
        db.commit()
    limit = int(a.get("limit") or 40)
    before = a.get("before")
    sql = "select seq, role, ts, tools, body from msg where key = ?"
    params = [key]
    if before:
        sql += " and seq < ?"
        params.append(int(before))
    sql += " order by seq desc limit ?"
    params.append(limit)
    rows = db.execute(sql, params).fetchall()
    msgs = [{"seq": s, "role": r, "ts": ts or None, "tools": json.loads(tl) if tl else [], "text": b} for s, r, ts, tl, b in reversed(rows)]
    matches = []
    _, terms = parse_query(a.get("q"))
    fq = fts_query(terms)
    if fq:
        try:
            matches = [s for (s,) in db.execute("select seq from msg where msg match ? and key = ? order by seq", (fq, key))]
        except sqlite3.OperationalError:
            matches = []
    return {"key": key, "total": rec.get("msgs") or 0, "messages": msgs, "matches": matches,
            "words": [t for _, t in terms], "path": path, "model": rec.get("model"), "branch": rec.get("branch")}


def cmd_around(a):
    """Messages around one seq (for jumping to a search hit)."""
    key, seq = a.get("key"), int(a.get("seq") or 0)
    db = open_db()
    lo = max(1, seq - int(a.get("before") or 6))
    rows = db.execute("select seq, role, ts, tools, body from msg where key = ? and seq >= ? order by seq limit ?",
                      (key, lo, int(a.get("limit") or 40))).fetchall()
    rec = get(db, key) or {}
    return {"key": key, "total": rec.get("msgs") or 0,
            "messages": [{"seq": s, "role": r, "ts": ts or None, "tools": json.loads(tl) if tl else [], "text": b} for s, r, ts, tl, b in rows]}


def main():
    cmd = sys.argv[1] if len(sys.argv) > 1 else "list"
    try:
        a = json.loads(sys.argv[2]) if len(sys.argv) > 2 else {}
    except Exception:
        a = {}
    if a.get("home"):  # another home for the three stores and the index (tests, demos)
        global HOME, DB_PATH, CLAUDE, CODEX, AGY
        HOME = os.path.expanduser(a["home"])
        DB_PATH = os.path.join(HOME, ".cache", "herdr-sessions", "index-v1.db")
        CLAUDE = os.path.join(HOME, ".claude")
        CODEX = os.path.join(HOME, ".codex")
        AGY = os.path.join(HOME, ".gemini", "antigravity-cli")
    fn = {"list": cmd_list, "search": cmd_search, "read": cmd_read, "around": cmd_around,
          "live": lambda a: {"live": live_auto(roots_of(a))}}.get(cmd)
    if not fn:
        print(json.dumps({"error": "unknown command " + cmd}))
        return
    try:
        res = fn(a)
    except Exception as e:
        import traceback
        res = {"error": "%s: %s" % (type(e).__name__, e), "trace": traceback.format_exc()[-1500:]}
    sys.stdout.write(json.dumps(res, ensure_ascii=False))


if __name__ == "__main__":
    main()
