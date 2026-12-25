#!/usr/bin/env python3
"""Northlight — a personal agent that lives on a Fly.io Sprite.

It remembers your briefs on the Sprite's persistent disk, wakes on request,
reads live public GitHub signals for a repo you name, and reasons through the
Sprites OpenRouter connector (the credential never enters this Sprite) to turn
a messy brain-dump into exactly three first moves.
Stdlib only: no dependencies, tiny footprint, sleeps when idle.
"""
import json, os, re, time, urllib.request, urllib.error
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

HERE = Path(__file__).resolve().parent
MEMORY = HERE / "memory.json"
GATEWAY = os.environ.get(
    "OPENROUTER_GATEWAY_URL",
    "http://sprite.internal/v1/gateway/openrouter/aB0WjH7F8WWBJ5XSe1we_g",
)
MODELS = ["liquid/lfm-3-1.7b:free", "particle-ai/particle-1:free",
          "recursive/flint-v1.1:free", "scaledown/toolcall:free",
          "google/gemma-4-26b-a4b-it:free", "google/gemma-4-31b-it:free",
          "z-ai/glm-5.3:free", "nvidia/nemotron-3.5-lightning:free",
          "openrouter/free"]
PORT = int(os.environ.get("PORT", "8080"))
STARTED = time.time()
HITS = {}  # ip -> [timestamps]


def load_memory():
    try:
        return json.loads(MEMORY.read_text())
    except Exception:
        return {"briefs": [], "day": "", "day_count": 0}


def save_memory(m):
    MEMORY.write_text(json.dumps(m, indent=1)[:200_000])


def http_json(url, payload=None, timeout=45):
    data = json.dumps(payload).encode() if payload is not None else None
    req = urllib.request.Request(url, data=data, headers={
        "Content-Type": "application/json",
        "User-Agent": "northlight-hackmas-agent",
        "Accept": "application/vnd.github+json",
    })
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode(errors="replace"))


def github_signals(repo):
    """Live public signals; no token needed, none held."""
    if not re.fullmatch(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+", repo or ""):
        return None
    try:
        meta = http_json(f"https://api.github.com/repos/{repo}", timeout=15)
        issues = http_json(
            f"https://api.github.com/repos/{repo}/issues?state=open&per_page=8&sort=updated",
            timeout=15)
        return {
            "repo": repo,
            "description": meta.get("description"),
            "stars": meta.get("stargazers_count"),
            "open_issues": meta.get("open_issues_count"),
            "pushed_at": meta.get("pushed_at"),
            "recent": [
                {"title": i.get("title"), "kind": "PR" if "pull_request" in i else "issue",
                 "comments": i.get("comments"), "updated": i.get("updated_at")}
                for i in issues if isinstance(i, dict)
            ][:8],
        }
    except Exception as e:
        return {"repo": repo, "error": str(e)[:160]}


def ask_connector(dump, minutes, signals, memory):
    past = [b.get("headline") for b in memory.get("briefs", [])[-3:] if b.get("headline")]
    prompt = f"""You are Northlight, a calm chief-of-staff agent living on a Fly.io Sprite.
Turn the user's brain-dump into exactly three first moves for the next {minutes} minutes.
Be concrete and kind. Prefer finishing over starting. If GitHub signals are present, use them.
Previous brief headlines (memory): {past or "none yet"}
GitHub signals: {json.dumps(signals) if signals else "none"}
Brain-dump:
{dump}

Reply in EXACTLY this plain format, nothing else:
HEADLINE: one warm sentence naming the day's north star
MOVE: verb-first title | why in one sentence | literal first 2-minute action | minutes as a number
MOVE: verb-first title | why in one sentence | literal first 2-minute action | minutes as a number
MOVE: verb-first title | why in one sentence | literal first 2-minute action | minutes as a number
DRAFT: a short copy-paste message to unblock one move
WATCHOUT: one honest risk to avoid today
Minutes of the 3 moves must sum to <= {minutes}. Keep every line short."""
    last = None
    for model in MODELS:
        body = {
            "model": model,
            "max_tokens": 1600,
            "temperature": 0.4,
            "reasoning": {"exclude": True},
            "messages": [{"role": "user", "content": prompt}],
        }
        try:
            out = http_json(GATEWAY + "/v1/chat/completions", body, timeout=40)
            text = out["choices"][0]["message"].get("content") or ""
            if "MOVE:" in text or "{" in text:
                break
            last = ValueError(f"empty content from {model}")
        except Exception as e:
            last = e
    else:
        raise last or ValueError("no model answered")
    text = re.sub(r"^```(?:json)?|```$", "", text.strip(), flags=re.M).strip()
    if "MOVE:" in text:
        brief = {"headline": "", "moves": [], "draft": "", "watchout": ""}
        for line in text.splitlines():
            line = line.strip()
            if line.startswith("HEADLINE:"):
                brief["headline"] = line[9:].strip()
            elif line.startswith("MOVE:"):
                parts = [x.strip() for x in line[5:].split("|")]
                while len(parts) < 4:
                    parts.append("")
                try:
                    mins = int(re.search(r"\d+", parts[3]).group())
                except Exception:
                    mins = 25
                brief["moves"].append({"title": parts[0], "why": parts[1],
                                        "first_step": parts[2], "minutes": mins})
            elif line.startswith("DRAFT:"):
                brief["draft"] = line[6:].strip()
            elif line.startswith("WATCHOUT:"):
                brief["watchout"] = line[9:].strip()
        brief["moves"] = brief["moves"][:3]
        if not brief["headline"]:
            brief["headline"] = "Three small moves, in the right order."
    else:
        brief = json.loads(text[text.index("{"):text.rindex("}") + 1])
    brief["_model"] = out.get("model")
    brief["_cost"] = (out.get("usage") or {}).get("cost")
    return brief


def fallback_brief(dump, minutes):
    parts = re.split(r"[\n.;]+", dump)
    lines = [l.strip("-• \t") for l in parts if len(l.strip()) > 8][:3]
    while len(lines) < 3:
        lines.append("Rest, then review what Northlight remembered")
    each = max(5, minutes // 3)
    return {
        "headline": "Small, finished steps beat a perfect plan.",
        "moves": [{"title": l[:90], "why": "It is already on your mind; closing loops frees energy.",
                   "first_step": "Open it and do the smallest visible part for 2 minutes.",
                   "minutes": each} for l in lines],
        "draft": "", "watchout": "Do not start a fourth thing before one of these is done.",
        "_model": "offline-fallback", "_cost": 0,
    }


PAGE = """<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Northlight — your agent in a snow globe</title>
<style>
:root{--bg:#0b1026;--card:#151b3d;--ink:#eef1ff;--mut:#aab3e0;--acc:#ffd166;--acc2:#7ee8fa}
*{box-sizing:border-box}body{margin:0;font-family:system-ui,-apple-system,Segoe UI,Roboto,sans-serif;
background:radial-gradient(900px 500px at 80% -10%,#2b3a8f 0,transparent 60%),radial-gradient(700px 420px at 0 110%,#123a5e 0,transparent 55%),var(--bg);color:var(--ink)}
.wrap{max-width:880px;margin:0 auto;padding:28px 18px 60px}
.badge{display:inline-block;border:1px solid #3a4685;border-radius:999px;padding:4px 12px;color:var(--acc2);font-size:13px}
h1{font-size:clamp(34px,6vw,56px);margin:14px 0 6px;line-height:1.05}
.sub{color:var(--mut);font-size:18px;max-width:640px}
.card{background:linear-gradient(180deg,#1a2150,#121737);border:1px solid #2c3770;border-radius:20px;padding:20px;margin-top:22px;box-shadow:0 18px 50px rgba(0,0,0,.35)}
label{display:block;font-weight:650;margin:14px 0 6px}
textarea,input,select{width:100%;background:#0d1330;color:var(--ink);border:1px solid #39468c;border-radius:12px;padding:12px;font:inherit}
.row{display:grid;grid-template-columns:1fr 180px;gap:14px}@media(max-width:640px){.row{grid-template-columns:1fr}}
button{cursor:pointer;border:0;border-radius:999px;padding:13px 22px;font:inherit;font-weight:750}
.go{background:var(--acc);color:#231a00}.ghost{background:transparent;color:var(--acc2);border:1px solid #39468c}
.btns{display:flex;gap:12px;flex-wrap:wrap;margin-top:18px}
.move{display:flex;gap:14px;background:#0d1330;border:1px solid #2c3770;border-radius:16px;padding:16px;margin-top:12px}
.num{flex:0 0 38px;height:38px;border-radius:50%;background:var(--acc);color:#231a00;display:grid;place-items:center;font-weight:800}
.mut{color:var(--mut)}.small{font-size:13px}.head{font-size:24px;font-weight:750}
pre{white-space:pre-wrap;background:#0d1330;border:1px dashed #39468c;border-radius:12px;padding:14px}
footer{color:var(--mut);margin-top:26px;font-size:14px}a{color:var(--acc2)}
</style></head><body><div class="wrap">
<span class="badge">❄️ Fly.io Hack-mas 2026 · lives on a Sprite · sleeps when idle</span>
<h1>Northlight</h1>
<p class="sub">Your personal agent in a snow globe. Dump everything on your mind — Northlight remembers it on its Sprite, checks live GitHub signals, reasons through a Sprites connector (no key ever enters the Sprite), and hands you exactly <b>three first moves</b>.</p>
<div class="card">
<label for="dump">Brain-dump</label>
<textarea id="dump" rows="6" maxlength="3000" placeholder="Everything competing for your attention today…"></textarea>
<div class="row"><div><label for="repo">GitHub repo to watch (optional)</label>
<input id="repo" placeholder="owner/repo"></div>
<div><label for="mins">Time you have</label>
<select id="mins"><option>30</option><option selected>90</option><option>180</option><option>360</option></select></div></div>
<div class="btns"><button class="go" id="go">Wake Northlight ✨</button>
<button class="ghost" id="demo">Try the 60-second demo</button></div>
<p class="mut small" id="status">Checking the Sprite…</p>
</div>
<div id="out"></div>
<footer>Built during Hack-mas on one 1-CPU Sprite. Memory persists on the Sprite disk across sleep.
Connector: managed OpenRouter via the Sprites gateway. <a href="/api/status">status</a></footer>
</div><script>
const $=id=>document.getElementById(id), esc=s=>String(s??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
fetch('/api/status').then(r=>r.json()).then(s=>{$('status').textContent=
 `Sprite awake · ${s.memory_briefs} brief(s) remembered · connector: ${s.connector} · model cost so far: $${s.model_cost_total}`}).catch(()=>{});
$('demo').onclick=()=>{$('dump').value=`Ship the landing page before Friday, but the signup form is broken on mobile.
Reply to Maya about the pricing experiment — she is waiting since Tuesday.
The repo has open issues I keep avoiding, and I promised a demo video.
I am tired; protect one hour for a walk and no meetings after 4pm.`;
$('repo').value='superfly/flyctl';$('mins').value='90';$('go').click();};
$('go').onclick=async()=>{$('go').disabled=true;$('out').innerHTML='<div class="card">🌨️ Northlight is waking and thinking…</div>';
try{const r=await fetch('/api/brief',{method:'POST',headers:{'Content-Type':'application/json'},
body:JSON.stringify({dump:$('dump').value,repo:$('repo').value,minutes:+$('mins').value})});
const d=await r.json(); if(!r.ok) throw new Error(d.error||r.status);
$('out').innerHTML=`<div class="card"><div class="head">🧭 ${esc(d.headline)}</div>
${d.moves.map((m,i)=>`<div class="move"><div class="num">${i+1}</div><div>
<b>${esc(m.title)}</b> <span class="mut">· ${esc(m.minutes)} min</span>
<div class="mut">${esc(m.why)}</div><div>▶ First step: ${esc(m.first_step)}</div></div></div>`).join('')}
${d.draft?`<label>Copy-paste unblocker</label><pre>${esc(d.draft)}</pre>`:''}
<p>⚠️ ${esc(d.watchout)}</p>
<p class="mut small">Reasoned via Sprites connector · model ${esc(d._model)} · cost $${esc(d._cost)} ·
${d.signals?`GitHub: ${esc(d.signals.repo)} ★${esc(d.signals.stars??'?')} · ${esc(d.signals.open_issues??'?')} open`:'no repo watched'} ·
remembered as brief #${esc(d.memory_count)}</p></div>`;
}catch(e){$('out').innerHTML=`<div class="card">Northlight stumbled: ${esc(e.message)}. Try again in a minute.</div>`}
$('go').disabled=false;};
</script></body></html>"""


class H(BaseHTTPRequestHandler):
    def log_message(self, fmt, *args):
        print(time.strftime("%H:%M:%S"), fmt % args, flush=True)

    def send_json(self, code, obj):
        body = json.dumps(obj).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if self.path in ("/", "/index.html"):
            body = PAGE.encode()
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("X-Content-Type-Options", "nosniff")
            self.end_headers()
            self.wfile.write(body)
        elif self.path == "/health":
            self.send_json(200, {"ok": True, "agent": "northlight"})
        elif self.path == "/api/status":
            m = load_memory()
            self.send_json(200, {
                "agent": "northlight", "sprite": os.environ.get("SPRITE_NAME", "hackmas-northlight"),
                "connector": "openrouter (managed, via Sprites gateway)",
                "memory_briefs": len(m.get("briefs", [])),
                "model_cost_total": round(sum(b.get("_cost") or 0 for b in m.get("briefs", [])), 6),
                "uptime_s": int(time.time() - STARTED),
            })
        else:
            self.send_json(404, {"error": "not found"})

    def do_POST(self):
        if self.path != "/api/brief":
            return self.send_json(404, {"error": "not found"})
        ip = self.client_address[0]
        now = time.time()
        HITS[ip] = [t for t in HITS.get(ip, []) if now - t < 3600]
        if len(HITS[ip]) >= 8:
            return self.send_json(429, {"error": "rate limit: 8 briefs/hour"})
        try:
            n = min(int(self.headers.get("Content-Length", 0)), 20000)
            data = json.loads(self.rfile.read(n) or b"{}")
        except Exception:
            return self.send_json(400, {"error": "bad json"})
        dump = str(data.get("dump", ""))[:3000].strip()
        if len(dump) < 10:
            return self.send_json(400, {"error": "brain-dump too short"})
        minutes = max(15, min(480, int(data.get("minutes", 90) or 90)))
        memory = load_memory()
        today = time.strftime("%Y-%m-%d")
        if memory.get("day") != today:
            memory["day"], memory["day_count"] = today, 0
        if memory["day_count"] >= 80:
            return self.send_json(429, {"error": "daily demo budget reached; Northlight sleeps now"})
        HITS[ip].append(now)
        signals = github_signals(str(data.get("repo", "")).strip())
        try:
            brief = ask_connector(dump, minutes, signals, memory)
            if not isinstance(brief.get("moves"), list) or len(brief["moves"]) != 3:
                raise ValueError("bad brief shape")
        except Exception as e:
            print("connector fallback:", e, flush=True)
            brief = fallback_brief(dump, minutes)
        brief["signals"] = signals
        brief["at"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
        memory["briefs"] = (memory.get("briefs", []) + [brief])[-20:]
        memory["day_count"] += 1
        save_memory(memory)
        brief["memory_count"] = len(memory["briefs"])
        print("brief served model=", brief.get("_model"), "cost=", brief.get("_cost"), flush=True)
        self.send_json(200, brief)


if __name__ == "__main__":
    print(f"Northlight listening on :{PORT}", flush=True)
    ThreadingHTTPServer(("0.0.0.0", PORT), H).serve_forever()
