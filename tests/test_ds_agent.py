#!/usr/bin/env python3
"""Mock-DeepSeek test: tool loop writes a file, runs it, finishes. No spend."""
import json, os, subprocess, sys, tempfile, threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
calls = []

class Mock(BaseHTTPRequestHandler):
    def log_message(self, *a): pass
    def _json(self, obj):
        body = json.dumps(obj).encode()
        self.send_response(200); self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body))); self.end_headers()
        self.wfile.write(body)
    def do_GET(self):
        assert self.headers.get("Authorization", "").startswith("Bearer ")
        self._json({"data": [{"id": "deepseek-v4-pro"}, {"id": "deepseek-flash"}]})
    def do_POST(self):
        payload = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        calls.append(payload)
        n = len(calls)
        usage = {"prompt_tokens": 10, "completion_tokens": 5}
        if n == 1:
            msg = {"role": "assistant", "content": None, "tool_calls": [
                {"id": "c1", "type": "function", "function": {
                    "name": "write_file",
                    "arguments": json.dumps({"path": "hello.py",
                                             "content": "print(6*7)\n"})}}]}
        elif n == 2:
            # previous tool result must be fed back
            assert any(m.get("role") == "tool" and "wrote hello.py" in m["content"]
                       for m in payload["messages"])
            msg = {"role": "assistant", "content": None, "tool_calls": [
                {"id": "c2", "type": "function", "function": {
                    "name": "run_shell",
                    "arguments": json.dumps({"command": "python3 hello.py"})}}]}
        else:
            assert any(m.get("role") == "tool" and "42" in m["content"]
                       for m in payload["messages"])
            msg = {"role": "assistant", "content": "DONE hello.py prints 42"}
        self._json({"choices": [{"message": msg}], "usage": usage})

srv = HTTPServer(("127.0.0.1", 0), Mock)
threading.Thread(target=srv.serve_forever, daemon=True).start()
env = {**os.environ, "DEEPSEEK_BASE_URL": f"http://127.0.0.1:{srv.server_port}"}
env.pop("DEEPSEEK_API_KEY", None)  # exercise network-secret placeholder path

with tempfile.TemporaryDirectory() as ws:
    env["DS_WORKSPACE"] = ws
    probe = subprocess.run([sys.executable, str(ROOT / "ds_agent.py"), "--probe"],
                           env=env, capture_output=True, text=True)
    assert probe.returncode == 0, probe.stdout + probe.stderr
    assert json.loads(probe.stdout)["key_source"] == "network-secret-placeholder"

    run = subprocess.run([sys.executable, str(ROOT / "ds_agent.py"),
                          "create hello.py printing 6*7 and run it"],
                         env=env, cwd=ws, capture_output=True, text=True)
    assert run.returncode == 0, run.stdout + run.stderr
    assert "DONE hello.py prints 42" in run.stdout
    assert (Path(ws) / "hello.py").read_text() == "print(6*7)\n"
    assert "steps=3" in run.stderr and "'prompt_tokens': 30" in run.stderr

    # workspace escape must be refused by file tools
    sys.path.insert(0, str(ROOT)); os.environ["DS_WORKSPACE"] = ws
    import importlib, ds_agent; importlib.reload(ds_agent)
    assert ds_agent.run_tool("read_file", {"path": "../secret"}).startswith("ERROR")

print("ALL PASS: probe + 3-step tool loop (write/run/finish) + escape guard")
