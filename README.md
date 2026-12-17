<div align="center">

# herdr-session-viewer

**every claude code, codex and agy chat you ever had in a folder, in one dialog.<br>full-text search, one keypress to jump back in.**

a mod for [herdr](https://herdr.dev) · tested on macos, with linux servers as remote spaces · needs nothing but python3

[![license: mit](https://img.shields.io/badge/license-mit-black.svg)](LICENSE) ![herdr mod](https://img.shields.io/badge/herdr-mod-22a99a.svg) ![python 3.9+](https://img.shields.io/badge/python-3.9%2B-3776ab.svg)

![the sessions dialog: sessions grouped by day on the left, the full conversation on the right](docs/screenshots/sessions.png)

</div>

## the problem

you run agents all day. claude in one tab, codex in another, agy on the side. tuesday's chat where claude finally nailed the webhook bug? good luck finding it. it's somewhere in `~/.claude/projects` as jsonl soup, next to 900 one-shot `claude -p` runs from your scripts.

an archive only keeps what you archived on purpose. this mod finds **everything**, ranks it by when you last talked, and lets you resume it in one hit.

## what you get

- **one list, three tools.** claude code, codex and agy, mixed together. the newest last message is on top, grouped as today / yesterday / this week / by month.
- **scoped to the space.** it shows what ran in the space's folder, its subfolders and its git worktrees. you can repoint the folder per space.
- **search every message.** sqlite fts5 under the hood, so results show up as you type, with matches highlighted in the list and in the chat.
- **real preview.** the conversation opens from the bottom, with markdown, code and a summary of tool calls (`Edit ×3 · Bash`). "load earlier" pages back.
- **one-key resume.** ⏎ opens a new tab in the session's own folder and types the resume command for you. ⌥⏎ does the same in the background, so you can queue a few.
- **knows what's live.** a running session gets a `● live` tag, and the button becomes **go to tab**. no second copy gets started.
- **noise off by default.** sub-agents never show up. sdk runs, `codex exec`, agent-driven sessions and fan-out batches sit behind one **automation** toggle.
- **remote machines.** a space on a server? the scanner runs there through herdr-core. you install nothing on the box, it only needs python3.
- **read-only on your agents' data.** it never writes to `~/.claude`, `~/.codex` or `~/.gemini`. its own stuff is the index in `~/.cache/herdr-sessions` plus a few settings in herdr's mod storage.

![searching "webhook": one hit, the matches highlighted in the conversation](docs/screenshots/search.png)

## install

you need **herdr**, plus **python 3.9+ with sqlite fts5** on every machine you browse. the python.org, homebrew and macos system builds all have it, and so do most linux distros.

optional: **zstd**. codex compresses archived chats (`*.jsonl.zst`), and on python below 3.14 the scanner needs the `zstd` binary to read them (`brew install zstd` / `apt install zstd`). without it those chats still show up in the list, and the preview tells you what's missing.

```sh
git clone https://github.com/yigitkonur/herdr-session-viewer.git
cd herdr-session-viewer && ./install.sh
```

or the one-liner:

```sh
curl -fsSL https://raw.githubusercontent.com/yigitkonur/herdr-session-viewer/main/install.sh | sh

# flags go after `sh -s --`
curl -fsSL https://raw.githubusercontent.com/yigitkonur/herdr-session-viewer/main/install.sh | sh -s -- --key ctrl-shift-o
```

the installer:

1. checks python3 and fts5
2. copies `mods/sessions` into `~/.config/herdr-app/mods/` (it backs up whatever's there first)
3. binds **⌘O**, but only if your `keys.json` exists and ⌘O is free
4. runs `herdr-app check` on it

herdr hot-reloads mods, so there's no restart.

| flag | does |
|---|---|
| `--key <combo>` | bind another shortcut (`--key cmd-shift-o`). off macos there's no default, so pass one |
| `--no-key` | leave `keys.json` alone |
| `--force` | replace a *different* mod that's already called `sessions` (it gets backed up) |
| `--uninstall [--purge]` | remove the mod and its shortcut. `--purge` drops this machine's search index too (remote machines keep theirs in `~/.cache/herdr-sessions`) |
| `HERDR_APP_HOME=…` | install into another herdr home |

backups go to `~/.local/share/herdr-session-viewer/backups/`.

<details>
<summary><b>rather let your agent do it?</b></summary>

herdr's own guide has a flow for mods made by other people. point your agent at this repo and say "add this herdr mod". it reads [`RECIPE.md`](RECIPE.md), copies `mods/sessions`, merges [`keys.json`](keys.json) and runs `herdr-app check`.

</details>

<details>
<summary><b>manual install</b></summary>

```sh
cp -R mods/sessions ~/.config/herdr-app/mods/
# then add this under "global" in ~/.config/herdr-app/keys.json:
#   "cmd-o": "mod.open:sessions"
```

don't create a fresh `keys.json` that holds just this one line. herdr would treat it as your whole keymap.

</details>

## use it

there are three ways to open it: **⌘O**, the command palette (**"sessions in this space"**), or your own button (see [hook it into your chrome](#hook-it-into-your-chrome)). the search box has focus right away. **esc** closes it.

| key | does |
|---|---|
| `↑` `↓` / `pgup` `pgdn` | move through the list |
| `⏎` / double-click | resume in a new tab (or go to its tab when it's live) |
| `⌥⏎` | resume in the background, dialog stays open |
| `⇥` / `⇧⇥` | cycle all → claude → codex → agy |
| `⌘⇧C` | copy `cd <folder> && claude --resume <id>` |
| `esc` | close (or cancel the path editor) |

### search syntax

| you type | finds |
|---|---|
| `webhook retry` | sessions that have every word (prefix match, so `retr` works while you type) |
| `"double charge"` | the exact phrase |
| `you: stripe` | only your own messages |
| `ai: migration` | only the assistant's replies |

it also matches titles, folders, branches, models and session ids, and it ignores accents.

### which folder

by default a space's folder is the git root of its first terminal, plus every worktree of that repo. click the path in the header, or pick **path…** from a space menu if you wired one up. you can then type a folder, pick one, use the current pane's folder, or go back to **automatic**. the choice is saved per space.

**subfolders** is on unless the root is your home folder, where it would list everything on the machine. it's also saved per space.

## how resume works

| the session is… | what happens |
|---|---|
| live in a tab | it jumps to that tab, nothing new starts |
| archived with the optional [herdr-archive](https://github.com/yigitkonur/herdr-archive) mod | that mod's own restore runs, so you get the old tab name and spot back |
| anything else | a new tab opens in the session's folder and gets the command typed in: `claude --resume <id>`, `codex resume <id>` or `agy --conversation <id>` |
| a claude session whose folder is gone | the folder is recreated (empty) first, because claude finds sessions by folder |

the command gets typed into your shell, not exec'd, so your aliases and wrappers still apply. when the agent quits, the shell stays.

## where the data comes from

| tool | sessions | full text | hidden |
|---|---|---|---|
| claude code | `~/.claude/projects/*/*.jsonl` | same files | sidechains, sub-agents |
| codex | `~/.codex/state_5.sqlite` (threads) | each thread's rollout jsonl | sub-agent threads |
| agy | `~/.gemini/antigravity-cli/conversation_summaries.db` | `brain/<id>/…/transcript.jsonl` | nested conversations |

**automation** means sdk entrypoints, `codex exec`, sessions driven by another agent, and fan-out batches (3+ sessions with the same opening prompt within 3 hours). they're counted in the header and hidden until you flip the toggle.

the index is `~/.cache/herdr-sessions/index-v1.db` on each machine. jsonl gets read incrementally, so after the first run only new bytes are parsed. a big first index fills in a batch at a time while the list is already up (`indexing 120 more…`). delete the file whenever you want and it rebuilds itself.

## hook it into your chrome

the mod is a dialog overlay, so it never takes space in your layout. you can open it from anything:

```js
import { run, setShared } from "herdr";

// open for the shown space
run("mod.open", { name: "sessions" });

// open for a specific space, straight into the path editor
setShared("sessions.open", { space: spaceId, editPath: true, at: Date.now() });
run("mod.open", { name: "sessions" });
```

`sessions.open` is read once and only counts for 5 seconds. the chosen folders live in `shared("space.paths")` as `{ [spaceId]: "/abs/path" }`, so your own mods can read them too. `history.svg` and `folder-search.svg` ship in the mod for menu rows like that.

### scripting

while the dialog is open, it takes commands, so agents and scripts can drive it. commands take no arguments, so the value rides in the name:

```sh
herdr-app do sessions.query-webhook          # type into search
herdr-app do sessions.select-claude-<id>     # select a session
herdr-app do sessions.resume                 # ⏎   (resume-bg = ⌥⏎)
herdr-app do sessions.tool-codex             # all | claude | codex | agy
herdr-app do sessions.space-<spaceId>        # switch the dialog to another space
herdr-app do sessions.up / sessions.down / sessions.focus
```

the scanner works on its own too, which is handy for debugging:

```sh
python3 mods/sessions/scanner.py list   '{"roots": ["/path/to/repo"], "sub": true}'
python3 mods/sessions/scanner.py search '{"roots": ["/path/to/repo"], "sub": true, "q": "webhook"}'
python3 mods/sessions/scanner.py read   '{"key": "claude:<session-id>", "limit": 20}'
# add "home": "/some/fixture/home" to point it at fake ~/.claude, ~/.codex, ~/.gemini
```

## privacy

everything stays on the machine it came from. the scanner reads your local session files and writes one sqlite index next to them. no network calls, no telemetry, no api keys. on a remote space, the chat text travels over herdr-core's own connection to your window and nowhere else.

## known quirks

- **claude in your home folder.** if the session ran in `~`, claude asks its folder-trust question first. answer it once and you're in.
- **archived codex threads.** codex asks "unarchive and resume?" first. say yes.
- **keys.json goes manual.** once `keys.json` is edited (by you or the installer), herdr stops adding new default shortcuts to it on upgrade. that's herdr's rule, not ours. use `--no-key` if you'd rather bind it yourself.
- **turkish dotless ı.** `ı` folds to `i` in the list filter, but sqlite's tokenizer keeps it apart, so a few full-text matches with `ı` can slip.
- **only these three tools.** cursor, aider and friends aren't read (yet). prs welcome.

## troubleshooting

| you see | try |
|---|---|
| `python3: command not found` / fts5 error in the dialog | install python 3.9+ on *that* machine (remote spaces run the scanner there) |
| "this archived codex chat is zstd-compressed" | install `zstd` on that machine (or use python 3.14+), then reopen it |
| `unknown command sessions.…` | the dialog isn't open; those commands only work while it is |
| an empty list in a busy repo | check the path in the header, then flip **subfolders** and **automation** |
| stale or weird results | `rm -rf ~/.cache/herdr-sessions` on that machine and reopen the dialog |
| the mod doesn't load | `herdr-app check ~/.config/herdr-app/mods/sessions` says why |

## uninstall

```sh
./install.sh --uninstall          # add --purge to delete the index as well
```

## what's inside

```
mods/sessions/
  mod.json      dialog overlay (90% × 88%), palette entry
  main.js       the ui: header, filters, list, preview, keys
  data.js       runs scanner.py on the space's machine via exec()
  restore.js    live → go to tab · archived → archive restore · else new tab + resume line
  scanner.py    stdlib-only indexer + fts5 search, prints json
  logos/*.png   tool logos (codex-light.png = the dark mark for light themes)
  *.svg         close, search, history and folder-search icons
install.sh      the installer above
keys.json       the shortcut this mod expects (herdr's mod-sharing format)
RECIPE.md       a brief to rebuild it from scratch
```

## license

[mit](LICENSE). the claude, codex and gemini logos belong to their owners and only label which tool a session came from. not affiliated with herdr, anthropic, openai or google.
