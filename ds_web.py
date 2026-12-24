#!/usr/bin/env python3
"""Human web chat UI (IBM Carbon design language) for the DeepSeek agent
inside the Antigravity remote VM. No command lines for the human:

  python3 ds_web.py            # then open http://127.0.0.1:8765

Bridges browser -> ds_daemon (bash-mode dispatch) -> ds_agent in the VM.
No Gemini model message is sent. Binds localhost only: anyone who can open
this page can make DeepSeek run shell commands in the VM, so do not expose
it beyond your own machine without your own auth/reverse-proxy layer.
"""
import argparse, json, os
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import ds_remote

PAGE = """<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>DeepSeek in Antigravity VM</title>
<style>
:root{--bg:#f4f4f4;--layer:#ffffff;--text:#161616;--muted:#525252;
--border:#e0e0e0;--blue:#0f62fe;--blue-h:#0353e9;--tag:#e0e0e0}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--text);
font-family:"IBM Plex Sans",-apple-system,"Segoe UI",Roboto,sans-serif}
header{background:#161616;color:#fff;padding:14px 20px;display:flex;
align-items:center;gap:14px;flex-wrap:wrap}
header h1{font-size:16px;font-weight:600;margin:0}
header .sub{color:#c6c6c6;font-size:13px}
#dot{width:10px;height:10px;border-radius:50%;background:#8d8d8d;display:inline-block}
#dot.ok{background:#42be65}#dot.bad{background:#fa4d56}
main{max-width:900px;margin:0 auto;padding:20px 16px 170px}
.msg{background:var(--layer);border:1px solid var(--border);border-left:3px solid var(--tag);
padding:14px 16px;margin:12px 0;white-space:pre-wrap;word-break:break-word;
font-size:15px;line-height:1.55}
.msg.user{border-left-color:var(--blue)}
.msg .who{font-size:12px;color:var(--muted);text-transform:uppercase;
letter-spacing:.06em;margin-bottom:6px}
.msg .meta{font-size:12px;color:var(--muted);margin-top:8px}
footer{position:fixed;left:0;right:0;bottom:0;background:var(--layer);
border-top:1px solid var(--border)}
.bar{max-width:900px;margin:0 auto;padding:12px 16px;display:flex;gap:10px;
align-items:flex-end;flex-wrap:wrap}
textarea{flex:1;min-width:240px;border:none;border-bottom:2px solid #8d8d8d;
background:var(--bg);padding:12px;font:inherit;font-size:15px;resize:vertical;
min-height:52px;max-height:160px;outline:none}
textarea:focus{border-bottom-color:var(--blue)}
button{background:var(--blue);color:#fff;border:none;padding:14px 22px;
font:inherit;font-size:15px;cursor:pointer}
button:hover{background:var(--blue-h)}button:disabled{background:#c6c6c6;cursor:wait}
button.ghost{background:transparent;color:var(--text);border:1px solid #8d8d8d}
select{padding:13px;border:none;border-bottom:2px solid #8d8d8d;background:var(--bg);font:inherit}
label{font-size:13px;color:var(--muted)}
</style></head><body>
<header><span id="dot"></span><h1>DeepSeek in Antigravity VM</h1>
<span class="sub" id="status">checking daemon…</span></header>
<main id="log">
<div class="msg"><div class="who">System</div>Talk directly to DeepSeek
operating your Antigravity remote VM (shell + files). Multi-turn session
memory is kept in the VM. No Gemini quota is used.</div>
</main>
<footer><div class="bar">
<textarea id="input" placeholder="Ask DeepSeek to do something in the VM… (Ctrl+Enter to send)"></textarea>
<select id="model"><option value="deepseek-flash">V4.1 Flash</option>
<option value="deepseek-v4-pro">V4 Pro</option></select>
<button class="ghost" id="reset" title="Clear session memory">Reset</button>
<button id="send">Send</button>
</div></footer>
<script>
const log=document.getElementById('log'),input=document.getElementById('input'),
send=document.getElementById('send'),dot=document.getElementById('dot'),
statusEl=document.getElementById('status');let resetNext=false;
function add(who,text,cls,meta){const d=document.createElement('div');
d.className='msg '+(cls||'');const w=document.createElement('div');
w.className='who';w.textContent=who;d.appendChild(w);
d.appendChild(document.createTextNode(text));
if(meta){const m=document.createElement('div');m.className='meta';
m.textContent=meta;d.appendChild(m)}log.appendChild(d);
window.scrollTo(0,document.body.scrollHeight);return d}
async function poll(){try{const r=await fetch('/api/status');const j=await r.json();
dot.className=j.ok?'ok':'bad';
statusEl.textContent=j.ok?('daemon up '+j.uptime_s+'s · '+j.dispatches+' dispatches'):'daemon down';
}catch(e){dot.className='bad';statusEl.textContent='server unreachable'}}
poll();setInterval(poll,15000);
document.getElementById('reset').onclick=()=>{resetNext=true;
add('System','Session memory will be cleared on your next message.','')};
async function go(){const text=input.value.trim();if(!text)return;
input.value='';send.disabled=true;add('You',text,'user');
const wait=add('DeepSeek','Working in the VM…','');
try{const r=await fetch('/api/chat',{method:'POST',
headers:{'Content-Type':'application/json'},
body:JSON.stringify({message:text,model:document.getElementById('model').value,
reset:resetNext})});resetNext=false;const j=await r.json();
wait.remove();add('DeepSeek',j.reply||j.error||'(empty)','',
j.secs?('dispatch '+j.secs+'s · exit '+j.exit):'');
}catch(e){wait.remove();add('DeepSeek','Request failed: '+e,'')}
send.disabled=false;input.focus();poll()}
send.onclick=go;
input.addEventListener('keydown',e=>{if(e.key==='Enter'&&(e.ctrlKey||e.metaKey))go()});
input.focus();
</script></body></html>"""

TOKEN = os.environ.get("DS_WEB_TOKEN", "")

class Handler(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def _cors(self):
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Headers", "Content-Type, X-DS-Token")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")

    def _authed(self):
        return not TOKEN or self.headers.get("X-DS-Token") == TOKEN

    def do_OPTIONS(self):
        self.send_response(204); self._cors(); self.end_headers()

    def _json(self, obj, code=200):
        body = json.dumps(obj).encode()
        self.send_response(code); self._cors()
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if self.path.startswith("/api/") and not self._authed():
            self._json({"error": "unauthorized"}, 401); return
        if self.path == "/api/status":
            try:
                self._json(ds_remote.call({"op": "status"}, timeout=10))
            except Exception:
                self._json({"ok": False}, 503)
            return
        body = PAGE.encode()
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_POST(self):
        if not self._authed():
            self._json({"error": "unauthorized"}, 401); return
        if self.path != "/api/chat":
            self._json({"error": "not found"}, 404)
            return
        try:
            req = json.loads(self.rfile.read(
                int(self.headers.get("Content-Length", 0))) or b"{}")
            msg = (req.get("message") or "").strip()
            if not msg:
                self._json({"error": "empty message"}, 400)
                return
            model = req.get("model") or "deepseek-flash"
            if model not in ("deepseek-flash", "deepseek-v4-pro"):
                self._json({"error": "unknown model"}, 400)
                return
            r = ds_remote.bash(ds_remote.agent_cmd(
                msg, model, bool(req.get("reset"))))
            self._json({"reply": r["out"], "exit": r["exit"],
                        "secs": r["secs"]})
        except Exception as e:
            self._json({"error": f"{type(e).__name__}: {e}"}, 500)

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=8765)
    ap.add_argument("--host", default="127.0.0.1",
                    help="use 0.0.0.0 for phone access on LAN/Tailscale; "
                         "set DS_WEB_TOKEN then")
    ap.add_argument("--token", default="",
                    help="require X-DS-Token header (or DS_WEB_TOKEN env)")
    a = ap.parse_args()
    global TOKEN
    if a.token:
        TOKEN = a.token
    if a.host not in ("127.0.0.1", "localhost") and not TOKEN:
        print("WARNING: exposed without token; anyone reachable can run "
              "shell in the VM via DeepSeek. Set --token.")
    srv = ThreadingHTTPServer((a.host, a.port), Handler)
    print(f"DeepSeek VM chat: http://{a.host}:{a.port}  (Ctrl+C to stop)")
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass

if __name__ == "__main__":
    main()
