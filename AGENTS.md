# AGENTS.md

Direct Antigravity VM access (raw `--bash` dispatch, no model/quota) +
DeepSeek agent inside the VM. Renamed from antigravity-deepseek-remote. — driving DeepSeek in an Antigravity remote VM

You are an AI agent with shell access. This repo lets you run tasks on
DeepSeek (user's own API key) inside the user's Google Antigravity Remote
Agent VM, spending **zero Gemini quota** per dispatch.

## Contract

Prerequisites (user-owned, do not fake them):
- `agy` CLI installed and signed in on this machine.
- A remote Antigravity conversation/environment already exists.
- DeepSeek key saved as an Antigravity **Network secret**: host
  `api.deepseek.com`, Bearer, placeholder env var `DEEPSEEK_API_KEY`.
  Never ask the user to paste the key in chat or a file.

Setup:
```bash
export DS_CONV_TITLE="<substring of the remote conversation title>"
python3 ds_remote.py --install   # expect probe {"ok": true, ...}
```

Run work:
```bash
python3 ds_remote.py "task + acceptance criteria"  # sync turn, session memory
python3 ds_remote.py --bg "long task"              # continuous VM job
python3 ds_remote.py --wait <job_id>               # block until done
python3 ds_remote.py --bash '<shell>'              # inspect/verify yourself
python3 ds_remote.py --reset "new topic"           # fresh session
```
Default model `deepseek-flash`; `--model deepseek-v4-pro` for harder work.
Exit code 0 = dispatch succeeded; the agent's own summary + token usage are
printed. Verify claimed results yourself with `--bash` (run the tests, cat
the files) — do not relay unverified claims.

## Invariants

- Never send a Gemini chat message to the remote conversation to get work
  done; bash-mode dispatch is the whole point. Messaging a context-heavy
  conversation can cost several % of weekly quota.
- One active DeepSeek turn at a time (shared `.ds_session.json` in the VM).
  The daemon serializes sync dispatches; do not run a sync turn while a
  `--bg` job is running.
- Long sessions balloon prompt tokens. `--reset` per topic.
- The VM sees only a placeholder key; never print env secrets.

## Pitfalls (all hit live)

- A single-threaded dispatch daemon + short client timeout spawns a second
  daemon/CLI session while busy. This daemon is threaded with a
  single-instance guard; keep client status timeouts ≥30s.
- `A && B && nohup job & echo done` backgrounds the **whole chain** and the
  bash-mode terminal kills it. Use `;` separators and a `setsid` subshell
  (already done in `--bg`).
- Arbitrary placeholder Bearers are **not** overwritten by the secret proxy;
  the registered placeholder env-var value must be sent (ds_agent does).
- New remote conversations can fail with a running-environments limit;
  resume an existing conversation instead of creating one.
- Multiline `--bash` scripts must not be inlined into the typed terminal
  line (the UI submits lines separately; the wrapper's trailing `; }`
  becomes a syntax error and the dispatch hangs until timeout). The
  daemon base64-wraps every command (`wrap_command` in ds_daemon.py).
  The typed line also has a practical length limit (~40KB single line
  hung live): upload payloads in ~2000-char base64 chunks, as
  `--install` does.
- Typed-command echo contains your completion marker text; match
  `MARKER:<digits>` so only real output counts (daemon does this).

## Files

- `ds_agent.py` — runs in the VM; stdlib only; tools: shell + file read/write/list.
- `ds_daemon.py` — local persistent `agy` session + unix-socket dispatch.
- `ds_remote.py` — client CLI (see `--help`).
- `ds_web.py` — human Carbon-styled web chat on localhost:8765 (same session).
- `mobile.html` + `android/` — phone chat / WebView app; bridge needs LAN/Tailscale + token.
- `.agents/` — optional Antigravity skill + environment probe hook.
- `tests/test_ds_agent.py` — offline mock test, no key needed.
