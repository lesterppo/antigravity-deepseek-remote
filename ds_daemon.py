#!/usr/bin/env python3
"""Persistent dispatch daemon: holds ONE resumed agy remote session open
and runs bash-mode commands in the Antigravity VM on demand.

Resume overhead (~60-90s) is paid once at daemon start; each dispatch is
then just: press !, type command, wait for its unique END marker.
No Gemini model message is ever sent. Commands are serialized (the VM
DeepSeek session file is shared state).

Protocol: unix socket, one JSON line in / one JSON line out.
  {"cmd": "<bash>"}                 -> {"ok":bool,"exit":int,"out":str,"secs":f}
  {"op": "status"}                  -> {"ok":true,"uptime_s":...,"dispatches":n}
  {"op": "stop"}                    -> {"ok":true} then daemon exits
"""
import base64, fcntl, json, os, pty, re, select, signal, socket, struct
import sys, termios, threading, time, uuid
from pathlib import Path

HERE = Path(__file__).resolve().parent
SOCK = HERE / ".ds_daemon.sock"
ANSI = re.compile(r"\x1b\[[0-9;?]*[a-zA-Z]|\x1b\][^\x07]*\x07|\x1b[()][0-9A-B]|\r")
TITLE_SEARCH = os.environ.get("DS_CONV_TITLE", "")  # substring of your remote conversation title; empty = most recent


def wrap_command(cmd, tok):
    """Single-line terminal-safe wrapper for a bash command.

    The command is base64-encoded and decoded in the VM, so multiline
    scripts (and quotes/newlines generally) survive being typed into
    the terminal UI. Inlining a multiline cmd into ``{ cmd; }``
    breaks: the UI submits lines separately and the trailing ``; }``
    is a bash syntax error, hanging the dispatch until timeout.
    Pipeline exit status is the decoded script's exit status.
    Note the typed line still has a practical length limit: upload
    large payloads in ~2000-char base64 chunks (as --install does),
    not as one giant line.
    """
    b64 = base64.b64encode(cmd.encode()).decode()
    return (f"echo DSSTART_{tok}; {{ echo {b64} | base64 -d | bash; }}; "
            f"echo DSEND_{tok}:$?")

class Session:
    def __init__(self):
        self.lock = threading.Lock()
        self.dispatches = 0
        self.started = time.time()
        pid, fd = pty.fork()
        if pid == 0:
            os.chdir(HERE); os.environ["TERM"] = "xterm-256color"
            os.execv(os.path.expanduser("~/.local/bin/agy"),
                     ["agy", "--remote-agent", "--model", "gemini-helium-low"])
        self.pid, self.fd = pid, fd
        fcntl.ioctl(fd, termios.TIOCSWINSZ, struct.pack("HHHH", 60, 220, 0, 0))
        self._drain(4, 90)
        os.write(fd, b"/resume\r"); self._drain(5, 120)
        if TITLE_SEARCH:
            os.write(fd, TITLE_SEARCH.encode()); self._drain(3, 60)
        os.write(fd, b"\r"); self._drain(8, 300)

    def _read_some(self, timeout=0.5):
        r, _, _ = select.select([self.fd], [], [], timeout)
        if not r:
            return ""
        try:
            chunk = os.read(self.fd, 65536)
        except OSError:
            return ""
        return ANSI.sub("", chunk.decode("utf-8", "replace"))

    def _drain(self, idle_s, max_s):
        out, last, start = "", time.time(), time.time()
        while time.time() - start < max_s:
            s = self._read_some(0.5)
            if s:
                out += s; last = time.time()
            elif time.time() - last >= idle_s and out:
                break
        return out

    def run(self, cmd, timeout_s=1800):
        """Run one bash-mode command; return (exit, clean_output, secs)."""
        with self.lock:
            tok = uuid.uuid4().hex[:12]
            wrapped = wrap_command(cmd, tok)
            t0 = time.time()
            os.write(self.fd, b"!"); time.sleep(0.25)
            self._drain(0.25, 5)
            data = wrapped.encode()
            for j in range(0, len(data), 1000):
                os.write(self.fd, data[j:j+1000]); time.sleep(0.02)
            os.write(self.fd, b"\r")
            buf, end_re = "", re.compile(rf"DSEND_{tok}:(\d+)")
            exit_code = None
            while time.time() - t0 < timeout_s:
                s = self._read_some(0.2)
                if s:
                    buf += s
                    m = end_re.search(buf)
                    # typed-command echo contains DSEND_tok:$? (no digits),
                    # so a digit match is the real completion marker; but
                    # require the START marker output first to be safe.
                    if m and f"DSSTART_{tok}" in buf[:m.start()]:
                        exit_code = int(m.group(1)); break
            self._drain(0.5, 8)  # let UI settle back to prompt
            self.dispatches += 1
            # extract between last START marker line and END marker
            start = buf.rfind(f"DSSTART_{tok}")
            body = buf[start:] if start >= 0 else buf
            body = body.split("\n", 1)[-1]
            body = end_re.split(body)[0]
            lines = [l.rstrip() for l in body.splitlines()
                     if l.strip() and not any(c in l for c in "⣾⣽⣻⢿⡿⣟⣯⣷")
                     and "Generating" not in l and "Loading" not in l
                     and "Working" not in l and "esc to" not in l
                     and "Auto is now" not in l and "Shift+Tab" not in l
                     and "for shortcuts" not in l and set(l.strip()) != {"─"}]
            return exit_code, "\n".join(lines).strip(), round(time.time() - t0, 1)

    def close(self):
        try:
            os.kill(self.pid, signal.SIGINT); time.sleep(1)
            os.kill(self.pid, signal.SIGTERM)
        except ProcessLookupError:
            pass

def main():
    if SOCK.exists():
        try:
            s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
            s.settimeout(3); s.connect(str(SOCK))
            s.sendall(b'{"op":"status"}\n')
            if s.recv(4096):
                print("daemon already running; exiting"); return 0
        except OSError:
            pass
        SOCK.unlink()
    sess = Session()
    srv = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    srv.bind(str(SOCK)); srv.listen(8)
    print(f"ds_daemon ready pid={os.getpid()} sock={SOCK}", flush=True)
    def handle(conn):
        with conn:
            data = b""
            while not data.endswith(b"\n"):
                chunk = conn.recv(65536)
                if not chunk:
                    break
                data += chunk
            try:
                req = json.loads(data or b"{}")
            except json.JSONDecodeError:
                req = {}
            if req.get("op") == "status":
                resp = {"ok": True, "uptime_s": round(time.time() - sess.started),
                        "dispatches": sess.dispatches}
            elif req.get("op") == "stop":
                conn.sendall(b'{"ok": true}\n')
                sess.close(); SOCK.unlink(missing_ok=True)
                os._exit(0)
            elif req.get("cmd"):
                code, out, secs = sess.run(req["cmd"],
                                           int(req.get("timeout_s", 1800)))
                resp = {"ok": code == 0, "exit": code, "out": out, "secs": secs}
            else:
                resp = {"ok": False, "error": "cmd or op required"}
            conn.sendall((json.dumps(resp) + "\n").encode())
    while True:
        conn, _ = srv.accept()
        threading.Thread(target=handle, args=(conn,), daemon=True).start()

if __name__ == "__main__":
    raise SystemExit(main())
