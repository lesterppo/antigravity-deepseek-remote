# antigravity-vm-access

**Direct access to a Google Antigravity Remote Agent VM** — raw shell,
file transfer, and background jobs via bash-mode dispatch, no Gemini
model message, no plan quota — **plus a DeepSeek agent inside the VM**
for autonomous multi-turn work. (Renamed from `antigravity-deepseek-remote`;
old URL redirects.)

Two modes, same channel:

1. **Direct (no model):** `ds_remote.py --bash '<batched script>'` — you or
   your agent author the work, the VM executes (measured 4 vCPU/15GB,
   cargo/node/java/Chrome, direct internet). ~11s/dispatch, batch everything.
2. **DeepSeek in-VM:** `ds_remote.py "task"` — autonomous tool-loop agent
   inside the VM, key via Network secret, zero Gemini quota.

## Why

Antigravity BYOK is a personal **Gemini** API key, for **local** conversations
only; remote (cloud) conversations always draw plan quota, and the CLI's
`--remote-agent` sessions reject API-key auth. There is no supported way to
re-point the built-in remote model router at DeepSeek.

But the remote environment officially provides a terminal, setup scripts,
skills, and **Network secrets** (proxy-injected API keys for allowed hosts).
This toolkit uses that sanctioned seam:

- `ds_agent.py` — stdlib-only DeepSeek tool-loop agent that runs **inside**
  the remote VM (full shell + workspace file tools, persistent multi-turn
  session, interactive `--chat` REPL).
- `ds_daemon.py` — local daemon holding one resumed `agy` CLI session open,
  dispatching commands into the VM via bash mode (`!`). No Gemini model
  message is ever sent. Dispatch ~12s after a one-time ~90s resume.
- `ds_remote.py` — client: sync multi-turn tasks, continuous background
  jobs in the VM (`--bg`/`--poll`/`--wait`), raw VM shell (`--bash`).
- `ds_web.py` — human web chat UI (IBM Carbon design language, localhost):
  talk to DeepSeek in the VM from a browser, no command lines.

Your DeepSeek key never exists inside the VM: Antigravity injects it via its
Network-secret proxy; the VM only sees a fake placeholder env var.

## Setup (once)

1. Install the Antigravity CLI (`agy`) and sign in with your Google account.
2. Start a remote conversation once (app, web, or `agy --remote-agent`) so a
   remote environment exists. Note its title.
3. In Antigravity **Settings → Environments → Network secrets**, add:
   - Name: `DeepSeek API Key`
   - Secret value: your DeepSeek API key (only ever enter it there)
   - Allowed hosts: `api.deepseek.com`
   - Auth format: `Bearer`
   - Placeholder env var: `DEEPSEEK_API_KEY`
4. Clone this repo and install the agent into the VM:

```bash
git clone https://github.com/lesterppo/antigravity-vm-access
cd antigravity-vm-access
export DS_CONV_TITLE="<substring of your remote conversation title>"
python3 ds_remote.py --install     # sha256-verified install + probe
```

`--install` should end with `{"ok": true, "models": ["deepseek-flash",
"deepseek-v4-pro"], "key_source": "env"}`.

## Use

```bash
python3 ds_remote.py "task with acceptance criteria"   # sync, multi-turn session
python3 ds_remote.py --bg "long continuous task"       # VM background job
python3 ds_remote.py --poll <job_id>                   # or --wait <job_id>
python3 ds_remote.py --bash 'ls -la'                   # raw shell in the VM
python3 ds_remote.py --reset "fresh topic"             # clear session memory
python3 ds_remote.py --model deepseek-v4-pro "..."     # default: deepseek-flash
python3 ds_remote.py --status | --stop-daemon
```

Or directly in the VM terminal (Antigravity app/web):

```bash
python3 ds_agent.py --chat --session .ds_session.json  # interactive REPL
python3 ds_agent.py "one-shot task"
python3 ds_agent.py --probe
```

DeepSeek operates the VM via `run_shell` (full shell) plus workspace-confined
`read_file` / `write_file` / `list_dir`. Session history persists at
`/home/antigravity/.ds_session.json` (stored tool results truncated to 2000
chars; `--reset` for a new topic — long sessions cost prompt tokens).

## Human web chat (no command lines)

```bash
python3 ds_web.py        # open http://127.0.0.1:8765
```

Carbon-styled chat page: message box, Flash/Pro selector, session reset,
daemon status. Same multi-turn VM session as the CLI.

**Mobile:** open `mobile.html` on your phone (or wrap it in a WebView app);
set the bridge server URL + token in its Server settings. For phone access
run the bridge reachable from the phone with a token:

```bash
DS_WEB_TOKEN=<choose-a-token> python3 ds_web.py --host 0.0.0.0
# phone: server http://<LAN-or-Tailscale-IP>:8765, token as above
```

Anyone who can reach the bridge with the token can make DeepSeek run shell
commands in the VM — keep it on LAN/Tailscale, never public internet.

**Android app:** `android/` is a native WebView shell (no Gradle) bundling
`mobile.html`; build with `cd android && bash build.sh` (needs Android SDK
build-tools 34 + JDK 21; generates its own debug keystore — keep it for
updates). Why LAN/Tailscale at all? The dispatching machine holds the
signed-in `agy` session and makes only *outbound* connections to Google,
so it needs no inbound route; a phone has no `agy` session, so it must
reach a bridge machine over LAN/Tailscale (or you relay via an agent that
already runs the bridge).

## For AI agents

Read [AGENTS.md](AGENTS.md) — commands, invariants, pitfalls, and the exact
setup contract. The `.agents/` folder (skill + environment hook) can be
attached to an Antigravity Remote project so new environments auto-probe.

## Verified behaviour

Live-tested end-to-end (2026-12-24): probe HTTP 200 via placeholder swap;
multi-turn session recall; a 3-turn complicated build task in the VM
(project + tests + feature + self-audit, 42 tests green) with Gemini quota
unchanged; concurrent clients serialize on the daemon; background jobs
survive terminal close (`setsid`).

Known limits: one active DeepSeek turn at a time (shared session file);
dispatch needs the `agy` CLI signed in on the dispatching machine; a remote
environment must already exist (new ones may hit Antigravity's
running-environments limit); the daemon is a local process — restart pays
the one-time resume again.

## Tests

```bash
python3 tests/test_ds_agent.py   # mock DeepSeek: probe + tool loop + escape guard
```

MIT licensed. Not affiliated with Google or DeepSeek. Use within both
providers' terms; this toolkit only uses official Antigravity surfaces
(terminal/bash mode, Network secrets, skills) and your own DeepSeek key.
