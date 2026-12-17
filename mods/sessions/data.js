// Talks to scanner.py on the space's machine (through herdr-core for other machines).
import { exec, appHome, checking } from "herdr";
import * as fs from "fs/promises";

// Read on every call (a 40 KB local file): an edited scanner applies without a reload.
async function script() {
  return fs.readFile(appHome() + "/mods/sessions/scanner.py", "utf8");
}

// One scanner call. Resolves its JSON, or { error }.
export async function scan(cmd, args, machine, timeout = 90000) {
  if (checking()) return { sessions: [], counts: {}, pending: 0 };
  try {
    const r = await exec("python3", ["-I", "-c", await script(), cmd, JSON.stringify(args)], { on: machine ?? undefined, timeout });
    if (r.code !== 0 && !r.stdout.trim()) return { error: (r.stderr || "scanner failed").trim().slice(-300) };
    try {
      return JSON.parse(r.stdout);
    } catch {
      return { error: "unreadable answer: " + (r.stderr || r.stdout).trim().slice(-200) };
    }
  } catch (e) {
    return { error: String(e?.message ?? e).slice(0, 300) };
  }
}

// The command that continues a session, typed into a shell so aliases and wrappers apply.
export function resumeLine(s) {
  const id = s.id;
  if (!/^[0-9A-Za-z-]+$/.test(id)) return null;
  if (s.tool === "claude") return "claude --resume " + id;
  if (s.tool === "codex") return "codex resume " + id;
  if (s.tool === "agy") return "agy --conversation " + id;
  return null;
}

export const q = (s) => (/^[A-Za-z0-9_@%+=:,./-]+$/.test(s) ? s : "'" + String(s).replace(/'/g, "'\\''") + "'");
