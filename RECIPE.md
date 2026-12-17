# Sessions

A dialog that lists every Claude Code, Codex and agy conversation that ran in the shown space's folder. The session whose last message is newest comes first. It searches the full text of every message as you type, previews the conversation, and resumes the selected one in a new tab with one key.

![Sessions](preview.png)

## What you see

A dialog overlay, 90% of the window wide and 88% tall, on the `popover` background. Top to bottom:

1. **Header, 56px.**
   - A 20px rounded tile in the space's color (`shared("space.colors")`, ansi names mapped to hex) holding the space's initial. When `shared("space.logos")` has an image for the space, the tile shows that instead.
   - Next to the tile, a 9.5px semibold caption in the same color: "THIS COMPUTER · SESSIONS", or the machine name.
   - Under the caption, the space name (14.5px) and the root path in `dim`. The path is shortened with `~`, followed by "· set by you" and "+N worktrees" when they apply.
   - On the right, from left to right:
     - Tool chips, 26px tall with 7px radius: "All", "Claude", "Codex", "agy". Each has its 13px logo and a count in `dim`. The selected chip is `selected`.
     - A 1px divider.
     - A "Subfolders" chip and an "Automation N" chip. Each gets a leading ✓ when it is on.
     - A close ×.
2. **Path editor**, only while it is open.
   - A line explaining the scope.
   - A 32px input with an `accent` border, or `blocked` when there is an error.
   - Buttons: Save (primary), Choose… (local machine only), This pane's folder, Automatic (only when a custom path is set), and Cancel.
3. **Search row, 52px.** A 34px input with an `accent` border and a search icon. Its placeholder is "Search titles and every message…   you: only yours · ai: only replies · "exact phrase"". On the right is a status line: "8 sessions", "Searching…", "indexing 120 more…" or an error.
4. **Body, split in two.**
   - **List (460px wide, at least 340px, border on the right).**
     - Day headings in 10.5px semibold `dim` capitals: TODAY, YESTERDAY, THIS WEEK, then the month name, with the year added when it isn't the current year.
     - Rows are 50px tall with an 8px radius. The first line holds:
       - a 14px tool logo (half opacity for automation);
       - the title at 12.8px;
       - tags at 10.5px: "● Live" in green, "Archived", "archived in Codex", the subfolder relative to the root, "folder gone" in `working`, and "N hits";
       - the relative age, right-aligned in a 36px column ("now", "12m", "3h", "4d", "Nov 27").
     - The second line, indented 22px, shows the search snippet with highlighted hits ("You: …" or "Claude: …"). Without a search it shows your last message, or "N messages" when that message equals the title.
     - After 200 rows comes a "Show 200 more of N" row.
   - **Preview (the rest of the width, on `background`).**
     - Its header holds the tool logo, the title (15px semibold), and the buttons "Copy command", "In background" and "Resume ⏎". The primary button reads "Go to tab" when the session is live and "Restore from archive" when it is archived.
     - Under that comes a meta line: tool · model · branch · N messages · last HH:MM.
     - Then the folder. When the folder is gone it gets the warning "this folder is gone; resume starts in <root>", and when the session is live it adds "● running in <terminal>".
     - Below the header, the messages appear as cards with a 10px radius. Your own messages sit on `raised`. Replies sit on `background` with a border, and their name is in the tool's hue (Claude #d97757, Codex #19b38a, agy #7c8cf8).
     - Each card shows the time and up to six tool chips ("Edit ×2", "Bash"). The body is markdown and selectable, capped at 6000 characters. Search words are highlighted at word starts.
     - The card that holds the search hit gets an `accent` border.
     - A "Load earlier messages (N)" row sits on top.
5. **Footer, 34px.** Key hints: ↑↓ select · ⏎ resume in a new tab · ⌥⏎ in background · ⇥ next tool · ⌘⇧C copy command, with esc close on the right.

## How it behaves

- **Opening.**
  - It opens with `mod.open {name: "sessions"}`. ⌘O is bound through `keys.json`, and the palette has "Sessions in this space".
  - When it opens, focus goes to the search box.
  - When `shared("sessions.open")` is under 5 seconds old, the dialog takes `{space, editPath}` from it and clears it.
- **Root.**
  - The root is the custom path in `shared("space.paths")[spaceId]` when one is set. Otherwise it is the git toplevel of the cwd of the first pane in the space, which falls back to the space folder and then to $HOME.
  - Every `git worktree list` entry is added as another root.
  - Subfolders default to on, except when the root is $HOME. The choice is stored per space in `localStorage`.
- **List.**
  - The scanner indexes within a time budget: 0.6s for the first call, then 2s per call. It returns `pending` while it is still behind, and the dialog keeps calling until that reaches 0.
  - The last full list is cached in `localStorage` and shown at once (marked stale) when the dialog opens again.
  - Automation sessions are hidden until the Automation chip is on. ⇥ and ⇧⇥ cycle the tool filter.
- **Search.**
  - The search runs 160ms after the last keystroke, through FTS5.
  - While the search runs, the list is filtered locally by title, last message, folder, branch, model and id.
  - Words are ANDed with prefix matching. `"…"` matches an exact phrase. `you:` and `ai:` limit matches to one side.
  - With a search active, the preview opens on the latest matching message (`around`). Without one, it opens on the last 30 messages.
- **Resume** (⏎, a double click, or the button):
  1. If the session is live in a terminal, the dialog selects that space and tab and focuses the pane.
  2. Otherwise, if an archive record holds the session and the archive mod ([herdr-archive](https://github.com/yigitkonur/herdr-archive), optional) is in the layout, it runs `archive.restore-<id>`.
  3. Otherwise it runs `tab.new {space, folder, name: title(36), focus}`, waits up to 12s for the new terminal, and then runs `hc send <terminal> "claude --resume <id>"` (or `codex resume <id>`, or `agy --conversation <id>`).

  When a Claude session's folder is gone, the dialog first runs `mkdir -p` on that folder (on the space's machine).

  ⌥⏎ resumes with `focus: false` and keeps the dialog open.
- **Esc** closes the path editor first, then the dialog.
- **Commands** work while the dialog is open: `sessions.focus`, `up`, `down`, `resume`, `resume-bg`, `tool-<all|claude|codex|agy>`, `query-<text>`, `select-<tool>-<id>`, `space-<id>`.
- There is no continuous animation. While loading, only the opacity drops.

## Built from

- **`mod.json`.** It sets `place: none`, `focusable`, and `overlay: {kind: dialog, width: 0.9, height: 0.88}`, plus one palette entry.
- **`main.js`** is one `View`. It uses:
  - from `gpui-base`: `v_flex`, `h_flex`, `InputState`, `Input`, `TextView.markdown().highlight_range()`, `ScrollHandle`;
  - from `herdr`: `spaces`, `panes`, `theme`, `shared`, `setShared`, `closeOverlay`, `props`, `exec`, `notify`, `pickFolder`, `run`, `nextCommand`, `checking`;
  - `cx.write_to_clipboard` to copy.
- **`data.js`** runs `exec("python3", ["-I", "-c", <scanner.py source>, cmd, json], {on: machine})`. The script is sent inline, so remote machines need only python3.
- **`restore.js`** uses `tab.new`, `tab.select`, `space.select`, `pane.focus`, `archive.restore-<id>`, `layout()` (to detect the archive mod), `exec("hc", ["send", …])` and `exec("mkdir")`.
- **`scanner.py`** uses only the Python 3.9+ standard library and SQLite FTS5.
  - Commands: `list`, `search`, `read`, `around`, `live`.
  - Its index lives at `~/.cache/herdr-sessions/index-v1.db`: table `sess` plus FTS5 `msg` (`unicode61 remove_diacritics 2`, prefix index). JSONL is read incrementally by byte offset.
  - It reads:
    - Claude: `~/.claude/projects/*/*.jsonl`, top-level files only;
    - Codex: `~/.codex/state_5.sqlite` threads and the rollout JSONL;
    - agy: `~/.gemini/antigravity-cli/conversation_summaries.db` and `brain/<id>/.system_generated/logs/transcript.jsonl`.
  - It finds live sessions from `hc ls --json` and `hc get <addr> --json` (the foreground pid and argv):
    - Claude: `~/.claude/sessions/<pid>.json`;
    - Codex: `logs_2.sqlite` by process uuid;
    - agy: its open `cli-*.log` file (through `/proc/<pid>/fd` or `lsof`).
- **Programs it runs:** python3, git, sh, mkdir, test, hc, pgrep and lsof, plus zstd for archived Codex chats (`.jsonl.zst`) on Python below 3.14. Without zstd those chats are listed, and the preview says what to install. It reads files outside its own folder (the three tools' stores) and writes only its index. It makes no network calls.
- **Art:** the Claude, Codex and Gemini logos (PNG). The Codex mark is white, so `codex-light.png` is a dark copy, used when the theme background is light (relative luminance above 0.34). There are also small stroke SVGs (close, search, history, folder-search).

## Watch out

- QuickJS has no `Intl`: `toLocaleString` ignores its options and prints a full date. Spell out month names yourself.
- `localStorage.getItem` returns `undefined`, not `null`, for a missing key. Test with `== null`.
- Python below 3.11 parses only 3 or 6 fraction digits in ISO times, and agy writes 1 to 9 of them, so pad them first.
- macOS's system SQLite can't open a WAL database with `mode=ro` when its `-wal`/`-shm` files are gone (the app is closed). Fall back to `immutable=1`, which is safe exactly then.
- Claude JSONL is compact JSON. Byte-level prefilters must look for `"type":"user"` without spaces, and test fixtures must be written compact too.
- Build the archived-session index and the live map once per render, never per row. `shared("archive.items")` can be large.
- A `space-` command can switch spaces while the root is being resolved. Guard each async step with the space id it started with.
- `nextCommand()` commands carry no arguments, so the value rides in the command name. They only arrive while the dialog is open.
- `claude --resume` finds a session by folder, so a session whose folder is gone must be resumed from a recreated folder of the same path.
- Most Claude sessions on a busy machine are automation (`claude -p`, SDK, agent workers). Classify them, or the list is noise. The rules:
  - an SDK entrypoint;
  - Codex `exec` or a non-interactive originator;
  - a first message wrapped in `<hc>`, or no human writing after the first prompt;
  - 3 or more sessions with the same 24-character opening prompt (digits removed) within 3 hours.
- The dialog closes when the window loses it. Testing by typing into the real window with synthetic keys loses characters; drive it with the `sessions.*` commands instead.

## Done when

- `herdr-app check mods/sessions` passes.
- In a repo with Claude, Codex and agy history, ⌘O lists the sessions of all three tools, newest last message first, grouped by day, with the right counts in the chips.
- Typing a word that appears only deep inside one assistant reply finds that session. The word is highlighted in the row snippet, and the preview opens on that message.
- ⏎ on a session that isn't running opens a new tab named after it, in its folder. The tool continues that conversation (`hc read` shows the old context).
- ⏎ on a session that is already running focuses its tab and starts no second process.
- Setting a path through the header changes the list. It survives a restart, and Automatic restores the old root.
- A space on a remote machine lists that machine's sessions, with nothing installed there besides python3.
