#!/usr/bin/env python3
"""Direct DeepSeek channel into the Antigravity remote VM, zero Gemini.

A persistent daemon (ds_daemon.py) holds the resumed agy session open, so
dispatches skip the ~2min resume. DeepSeek keeps a persistent multi-turn
session in the VM (/home/antigravity/.ds_session.json) and operates the VM
via full shell + file tools.

Usage:
  ds_remote.py "task" [--model deepseek-flash] [--reset]   # sync turn
  ds_remote.py --bg "long task"                            # VM background job
  ds_remote.py --poll <job_id> | --wait <job_id>
  ds_remote.py --bash "shell command"                      # raw VM shell
  ds_remote.py --install | --status | --stop-daemon
"""
import argparse, base64, hashlib, json, socket, subprocess, sys, time
import uuid
from pathlib import Path

HERE = Path(__file__).resolve().parent
SOCK = HERE / ".ds_daemon.sock"

def call(req, timeout=1900):
    s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    s.settimeout(timeout)
    s.connect(str(SOCK))
    s.sendall((json.dumps(req) + "\n").encode())
    data = b""
    while not data.endswith(b"\n"):
        chunk = s.recv(65536)
        if not chunk:
            break
        data += chunk
    return json.loads(data)

def ensure_daemon():
    try:
        return call({"op": "status"}, timeout=30)
    except (OSError, json.JSONDecodeError):
        pass
    log = open(HERE / ".ds_daemon.log", "ab")
    subprocess.Popen([sys.executable, str(HERE / "ds_daemon.py")],
                     stdout=log, stderr=log, start_new_session=True, cwd=HERE)
    print("[ds_remote] starting daemon (one-time resume ~60-90s)...",
          file=sys.stderr)
    for _ in range(60):
        time.sleep(5)
        try:
            return call({"op": "status"}, timeout=30)
        except (OSError, json.JSONDecodeError):
            continue
    raise SystemExit("daemon did not come up; see .ds_daemon.log")

def bash(cmd, timeout_s=1800):
    ensure_daemon()
    r = call({"cmd": cmd, "timeout_s": timeout_s}, timeout=timeout_s + 120)
    return r

def agent_cmd(task, model, reset=False):
    b64 = base64.b64encode(task.encode()).decode()
    rm = "rm -f .ds_session.json; " if reset else ""
    return (f"cd /home/antigravity && {rm}python3 ds_agent.py "
            f"--session .ds_session.json --model {model} "
            f"\"$(echo {b64} | base64 -d)\"")

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("task", nargs="?")
    ap.add_argument("--model", default="deepseek-flash")
    ap.add_argument("--reset", action="store_true")
    ap.add_argument("--bg", action="store_true", help="run as VM background job")
    ap.add_argument("--poll", metavar="JOB")
    ap.add_argument("--wait", metavar="JOB")
    ap.add_argument("--bash", metavar="CMD")
    ap.add_argument("--timeout", type=int, default=1800, help="dispatch timeout seconds (stuck-daemon guard)")
    ap.add_argument("--install", action="store_true")
    ap.add_argument("--status", action="store_true")
    ap.add_argument("--stop-daemon", action="store_true")
    a = ap.parse_args()

    if a.stop_daemon:
        try: print(call({"op": "stop"}, timeout=10))
        except OSError: print("daemon not running")
        return 0
    if a.status:
        print(ensure_daemon()); return 0
    if a.install:
        data = (HERE / "ds_agent.py").read_bytes()
        b64 = base64.b64encode(data).decode()
        cmds = [f"cd /home/antigravity && echo {b64[:2000]} > ds_agent.py.b64"]
        cmds += [f"echo {b64[i:i+2000]} >> ds_agent.py.b64"
                 for i in range(2000, len(b64), 2000)]
        cmds.append("base64 -d ds_agent.py.b64 > ds_agent.py && "
                    "sha256sum ds_agent.py && python3 ds_agent.py --probe")
        print("local sha256", hashlib.sha256(data).hexdigest(), file=sys.stderr)
        for c in cmds:
            r = bash(c)
        print(r["out"]); return 0 if r["ok"] else 1
    if a.bash:
        r = bash(a.bash, timeout_s=a.timeout)
        print(r["out"]); print(f"[{r['secs']}s exit={r['exit']}]", file=sys.stderr)
        return 0 if r["ok"] else 1
    if a.poll or a.wait:
        job = a.poll or a.wait
        while True:
            r = bash(f"cd /home/antigravity && if [ -f .ds_jobs/{job}.exit ]; "
                     f"then echo JOB_DONE:$(cat .ds_jobs/{job}.exit); "
                     f"else echo JOB_RUNNING; fi; tail -c 6000 .ds_jobs/{job}.log")
            done = "JOB_DONE:" in r["out"]
            if done or a.poll:
                print(r["out"]); return 0
            time.sleep(20)
    if not a.task:
        if a.reset:  # standalone session reset, no DeepSeek turn
            r = bash("cd /home/antigravity && rm -f .ds_session.json && echo SESSION_RESET")
            print(r["out"]); return 0 if r["ok"] else 1
        ap.error("task required")
    if a.bg:
        job = uuid.uuid4().hex[:8]
        inner = agent_cmd(a.task, a.model, a.reset).replace(
            "cd /home/antigravity && ", "")
        cmd = (f"cd /home/antigravity; mkdir -p .ds_jobs; "
               f"(setsid nohup bash -c '{inner}; echo $? > .ds_jobs/{job}.exit' "
               f"> .ds_jobs/{job}.log 2>&1 < /dev/null & echo $! > .ds_jobs/{job}.pid); "
               f"sleep 3; echo JOB_STARTED:{job}:$(cat .ds_jobs/{job}.pid); "
               f"ls -la .ds_jobs/{job}.log")
        r = bash(cmd)
        print(r["out"])
        print(f"poll: ds_remote.py --poll {job}   wait: ds_remote.py --wait {job}",
              file=sys.stderr)
        return 0
    r = bash(agent_cmd(a.task, a.model, a.reset))
    print(r["out"])
    print(f"[dispatch {r['secs']}s exit={r['exit']}]", file=sys.stderr)
    return 0 if r["ok"] else 1

if __name__ == "__main__":
    raise SystemExit(main())
