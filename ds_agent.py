#!/usr/bin/env python3
"""DeepSeek-driven coding agent that runs INSIDE an Antigravity Remote Agent VM.

Why: Antigravity BYOK is Gemini-key-only and local-only; remote (cloud)
conversations always draw plan quota. But the remote environment officially
provides a terminal, setup scripts, and Network secrets (proxy-injected API
keys for allowed hosts). This script is the DeepSeek half: it runs in that
VM, calls api.deepseek.com (key injected by the Network-secret proxy, or
DEEPSEEK_API_KEY env var as fallback), and executes file/shell tools locally
in the VM workspace. Gemini quota is spent only on the one bootstrap message
that starts the remote environment (or one dispatch shell call).

Stdlib only. Usage:
  ds-agent "task" [--model deepseek-v4-pro] [--max-steps 40]
  ds-agent --session .ds_session.json "follow-up"   # persistent multi-turn
  ds-agent --chat [--session .ds_session.json]      # interactive REPL
  ds-agent --probe          # GET /models, verifies key injection, no spend

Direct communication: run --chat in the VM terminal, or dispatch one-shot
--session turns from outside via Antigravity bash mode. Neither path sends
a Gemini model message. DeepSeek operates the VM through run_shell (full
shell) plus workspace-confined read/write/list file tools.
"""
import argparse, json, os, subprocess, sys, urllib.request, urllib.error
from pathlib import Path

BASE = os.environ.get("DEEPSEEK_BASE_URL", "https://api.deepseek.com")
WORKSPACE = Path(os.environ.get("DS_WORKSPACE", ".")).resolve()

TOOLS = [
    {"type": "function", "function": {
        "name": "run_shell",
        "description": "Run a shell command in the workspace. Returns stdout+stderr (truncated) and exit code.",
        "parameters": {"type": "object", "properties": {
            "command": {"type": "string"},
            "timeout_s": {"type": "integer", "default": 300}},
            "required": ["command"]}}},
    {"type": "function", "function": {
        "name": "read_file",
        "description": "Read a UTF-8 file inside the workspace.",
        "parameters": {"type": "object", "properties": {"path": {"type": "string"}},
                       "required": ["path"]}}},
    {"type": "function", "function": {
        "name": "write_file",
        "description": "Write (overwrite) a UTF-8 file inside the workspace, creating parent dirs.",
        "parameters": {"type": "object", "properties": {
            "path": {"type": "string"}, "content": {"type": "string"}},
            "required": ["path", "content"]}}},
    {"type": "function", "function": {
        "name": "list_dir",
        "description": "List a directory inside the workspace (recursive, max 500 entries).",
        "parameters": {"type": "object", "properties": {"path": {"type": "string", "default": "."}},
                       "required": []}}},
]

SYSTEM = (
    "You are a coding agent running inside a Linux VM workspace at %s. "
    "Use the tools to inspect, edit, build and test. Verify your work by "
    "running it. When done, reply with a concise summary: what changed, "
    "which files, and the exact verification output. Never print API keys "
    "or environment secrets." % WORKSPACE
)


def _inside(path: str) -> Path:
    p = (WORKSPACE / path).resolve()
    if p != WORKSPACE and WORKSPACE not in p.parents:
        raise ValueError(f"path escapes workspace: {path}")
    return p


def run_tool(name: str, args: dict) -> str:
    try:
        if name == "run_shell":
            r = subprocess.run(args["command"], shell=True, cwd=WORKSPACE,
                               capture_output=True, text=True,
                               timeout=int(args.get("timeout_s", 300)))
            out = (r.stdout + r.stderr)[-12000:]
            return f"exit={r.returncode}\n{out}"
        if name == "read_file":
            return _inside(args["path"]).read_text(encoding="utf-8", errors="replace")[:60000]
        if name == "write_file":
            p = _inside(args["path"]); p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(args["content"], encoding="utf-8")
            return f"wrote {p.relative_to(WORKSPACE)} ({len(args['content'])} chars)"
        if name == "list_dir":
            root = _inside(args.get("path", "."))
            entries = [str(p.relative_to(WORKSPACE)) for p in sorted(root.rglob("*"))
                       if ".git/" not in str(p)][:500]
            return "\n".join(entries) or "(empty)"
        return f"unknown tool {name}"
    except Exception as e:  # tool errors go back to the model, not fatal
        return f"ERROR {type(e).__name__}: {e}"


def api(path: str, payload: dict | None = None) -> dict:
    # Key resolution: env var if present (local use); otherwise a placeholder
    # Bearer that Antigravity's Network-secret proxy replaces for
    # api.deepseek.com, so the real key never exists inside the VM.
    key = os.environ.get("DEEPSEEK_API_KEY", "network-secret")
    req = urllib.request.Request(
        BASE + path,
        data=json.dumps(payload).encode() if payload is not None else None,
        headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"},
        method="POST" if payload is not None else "GET")
    with urllib.request.urlopen(req, timeout=600) as resp:
        return json.loads(resp.read())


def probe() -> int:
    try:
        data = api("/models")
        ids = [m["id"] for m in data.get("data", [])]
        print(json.dumps({"ok": True, "models": ids,
                          "key_source": "env" if os.environ.get("DEEPSEEK_API_KEY")
                          else "network-secret-placeholder"}))
        return 0
    except urllib.error.HTTPError as e:
        print(json.dumps({"ok": False, "http": e.code,
                          "hint": "401 = Network secret not injecting (check host "
                                  "api.deepseek.com + Bearer) or env key wrong"}))
        return 1


def turn(messages, model, max_steps):
    """One user turn: tool loop until final reply. Mutates messages."""
    usage = {"prompt_tokens": 0, "completion_tokens": 0}
    for step in range(1, max_steps + 1):
        resp = api("/chat/completions", {
            "model": model, "messages": messages, "tools": TOOLS,
            "tool_choice": "auto", "stream": False})
        u = resp.get("usage") or {}
        for k in usage:
            usage[k] += u.get(k, 0)
        msg = resp["choices"][0]["message"]
        messages.append(msg)
        calls = msg.get("tool_calls") or []
        if not calls:
            return msg.get("content") or "", usage, step
        for c in calls:
            fn = c["function"]
            try:
                args = json.loads(fn.get("arguments") or "{}")
            except json.JSONDecodeError:
                args = {}
            print(f"[ds-agent] step {step}: {fn['name']} "
                  f"{json.dumps(args)[:200]}", file=sys.stderr)
            messages.append({"role": "tool", "tool_call_id": c["id"],
                             "content": run_tool(fn["name"], args)})
    return f"[max steps {max_steps} reached]", usage, max_steps


def load_session(path):
    if path and Path(path).exists():
        try:
            msgs = json.loads(Path(path).read_text())
            if isinstance(msgs, list) and msgs:
                msgs[0] = {"role": "system", "content": SYSTEM}
                return msgs
        except Exception:
            pass
    return [{"role": "system", "content": SYSTEM}]


def save_session(path, messages):
    if path:
        # keep system + last 80 messages so context/cost stay bounded
        keep = []
        for m in messages[1:][-80:]:
            m = dict(m)
            if m.get("role") == "tool" and len(m.get("content") or "") > 2000:
                m["content"] = m["content"][:2000] + "\n[truncated in session]"
            keep.append(m)
        Path(path).write_text(json.dumps([messages[0]] + keep))


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("task", nargs="?", help="task for the DeepSeek agent")
    ap.add_argument("--model", default=os.environ.get("DS_MODEL", "deepseek-flash"))
    ap.add_argument("--max-steps", type=int, default=40)
    ap.add_argument("--probe", action="store_true")
    ap.add_argument("--chat", action="store_true", help="interactive REPL")
    ap.add_argument("--session", help="JSON file persisting conversation")
    ap.add_argument("--reset-session", action="store_true")
    a = ap.parse_args()
    if a.probe:
        return probe()
    if a.reset_session and a.session and Path(a.session).exists():
        Path(a.session).unlink()
    messages = load_session(a.session)

    if a.chat:
        print(f"DeepSeek direct chat ({a.model}) in {WORKSPACE}. "
              "/exit to quit, /reset to clear session.", file=sys.stderr)
        while True:
            try:
                line = input("deepseek> ").strip()
            except (EOFError, KeyboardInterrupt):
                print(); return 0
            if not line:
                continue
            if line == "/exit":
                return 0
            if line == "/reset":
                messages = [{"role": "system", "content": SYSTEM}]
                save_session(a.session, messages); continue
            messages.append({"role": "user", "content": line})
            reply, usage, steps = turn(messages, a.model, a.max_steps)
            save_session(a.session, messages)
            print(reply)
            print(f"[ds-agent] steps={steps} usage={usage}", file=sys.stderr)

    if not a.task:
        ap.error("task required (or --probe / --chat)")
    messages.append({"role": "user", "content": a.task})
    reply, usage, steps = turn(messages, a.model, a.max_steps)
    save_session(a.session, messages)
    print(reply)
    print(f"\n[ds-agent] steps={steps} model={a.model} usage={usage}",
          file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
