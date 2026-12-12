"""Schneller Start: Webserver sofort erreichbar, Ladebildschirm bis der Controller bereit ist.

uvicorn lädt dieses Modul (nur Standardbibliothek – startet in Millisekunden). Die eigentliche App
(FastAPI, Datenbank, Dienste) wird danach im Hintergrund geladen und gestartet. Bis dahin:
  * Browser bekommen einen Ladebildschirm, der sich selbst neu lädt, sobald alles bereit ist,
  * /boot/status liefert den Fortschritt (JSON),
  * /api/… und /healthz antworten mit 503 + Kopfzeile „X-SmartScan: starting“ (Agents und
    Processoren warten dann einfach und melden „Controller startet noch“).
"""
from __future__ import annotations

import asyncio
import json
import time
import traceback

_state = {"ready": False, "error": "", "step": "Webserver gestartet", "steps": [], "t0": time.time()}
_real = None                 # die eigentliche ASGI-App, sobald geladen
_shutdown: asyncio.Event | None = None
_lifespan_task: asyncio.Task | None = None


def step(text: str):
    """Fortschritt für den Ladebildschirm (wird auch aus app.main aufgerufen)."""
    if _state["steps"]:
        _state["steps"][-1]["done"] = round(time.time() - _state["t0"], 1)
    _state["steps"].append({"text": text, "at": round(time.time() - _state["t0"], 1), "done": None})
    _state["step"] = text
    print(f"[smart-scan] {text} …", flush=True)


async def _load():
    global _real, _lifespan_task
    loop = asyncio.get_running_loop()
    try:
        step("Programmteile laden")
        import os
        if os.environ.get("SMARTSCAN_BOOT_DELAY"):   # nur zum Testen des Ladebildschirms
            await asyncio.sleep(float(os.environ["SMARTSCAN_BOOT_DELAY"]))
        main = await loop.run_in_executor(None, __import__, "app.main")
        real = main.main.app
        # Lifespan der echten App durchlaufen (Startup jetzt, Shutdown beim Beenden)
        recv_q: asyncio.Queue = asyncio.Queue()
        started: asyncio.Future = loop.create_future()

        async def receive():
            return await recv_q.get()

        async def send(msg):
            t = msg["type"]
            if t == "lifespan.startup.complete" and not started.done():
                started.set_result(True)
            elif t == "lifespan.startup.failed" and not started.done():
                started.set_exception(RuntimeError(msg.get("message") or "Start fehlgeschlagen"))

        _lifespan_task = asyncio.create_task(real({"type": "lifespan", "asgi": {"version": "3.0"}, "state": {}},
                                                  receive, send))
        await recv_q.put({"type": "lifespan.startup"})
        await started
        if _state["steps"]:
            _state["steps"][-1]["done"] = round(time.time() - _state["t0"], 1)
        _real = real
        _real_queue[0] = recv_q
        _state.update(ready=True, step="Bereit")
        print(f"[smart-scan] Start abgeschlossen nach {time.time() - _state['t0']:.1f} s", flush=True)
    except Exception as exc:  # noqa: BLE001
        _state["error"] = f"{type(exc).__name__}: {exc}"
        _state["step"] = "Start fehlgeschlagen"
        print("[smart-scan] Start fehlgeschlagen:\n" + traceback.format_exc(), flush=True)


_real_queue: list = [None]


async def app(scope, receive, send):
    if scope["type"] == "lifespan":
        while True:
            msg = await receive()
            if msg["type"] == "lifespan.startup":
                asyncio.get_running_loop().create_task(_load())
                await send({"type": "lifespan.startup.complete"})
            elif msg["type"] == "lifespan.shutdown":
                if _real_queue[0] is not None and _lifespan_task is not None:
                    await _real_queue[0].put({"type": "lifespan.shutdown"})
                    try:
                        await asyncio.wait_for(_lifespan_task, 15)
                    except Exception:  # noqa: BLE001
                        pass
                await send({"type": "lifespan.shutdown.complete"})
                return
    if _real is not None:
        return await _real(scope, receive, send)
    if scope["type"] != "http":
        return   # z. B. WebSocket – gibt es nicht
    path = scope.get("path", "")
    if path == "/boot/status":
        return await _respond(send, 200, json.dumps(_public()).encode(), "application/json")
    if path.startswith("/api/") or path == "/healthz":
        body = json.dumps({"detail": "Controller startet noch", "starting": True, **_public()}).encode()
        return await _respond(send, 503, body, "application/json", [(b"retry-after", b"5"), (b"x-smartscan", b"starting")])
    if path.startswith("/static/") and path.endswith("icon.svg"):
        return await _respond(send, 200, ICON.encode(), "image/svg+xml")
    return await _respond(send, 200 if not _state["error"] else 500, PAGE.encode(), "text/html; charset=utf-8",
                          [(b"cache-control", b"no-store")])


def _public() -> dict:
    return {"ready": _state["ready"], "error": _state["error"], "step": _state["step"], "steps": _state["steps"],
            "elapsed": round(time.time() - _state["t0"], 1)}


async def _respond(send, status, body: bytes, ctype: str, extra=()):
    await send({"type": "http.response.start", "status": status,
                "headers": [(b"content-type", ctype.encode()), (b"content-length", str(len(body)).encode()), *extra]})
    await send({"type": "http.response.body", "body": body})


ICON = ('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 512 512"><rect width="512" height="512" rx="112" '
        'fill="#2c6db5"/><g fill="none" stroke="#fff" stroke-width="28" stroke-linecap="round" stroke-linejoin="round">'
        '<path d="M160 200V112h192v88"/><rect x="112" y="200" width="288" height="128" rx="20"/>'
        '<path d="M160 328v72h192v-72"/><path d="M168 264h.01"/></g></svg>')

PAGE = """<!DOCTYPE html>
<html lang="de"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover">
<meta name="theme-color" content="#eceff3" media="(prefers-color-scheme: light)">
<meta name="theme-color" content="#0f151c" media="(prefers-color-scheme: dark)">
<title>smart-scan startet …</title>
<link rel="icon" href="/static/icon.svg" type="image/svg+xml">
<script>try{var t=localStorage.getItem('ss_theme');if(t==='light'||t==='dark')document.documentElement.setAttribute('data-theme',t)}catch(e){}</script>
<style>
:root{--bg:#eceff3;--card:#fff;--ink:#1c2733;--ink2:#5d6b7a;--line:#dde3ea;--acc:#2c6db5;--ok:#2f9e5f;--err:#c8483a}
@media (prefers-color-scheme:dark){:root:not([data-theme=light]){--bg:#0f151c;--card:#17202a;--ink:#e6ecf2;--ink2:#8d9aa8;--line:#26313d;--acc:#5a9be6}}
:root[data-theme=dark]{--bg:#0f151c;--card:#17202a;--ink:#e6ecf2;--ink2:#8d9aa8;--line:#26313d;--acc:#5a9be6}
*{box-sizing:border-box}html,body{height:100%;margin:0}
body{background:var(--bg);color:var(--ink);font:15px/1.5 system-ui,-apple-system,"Segoe UI",Roboto,Inter,sans-serif;display:grid;place-items:center;padding:24px;
  background-image:radial-gradient(60rem 40rem at 50% -10%,color-mix(in srgb,var(--acc) 14%,transparent),transparent 70%)}
.box{width:min(380px,100%);text-align:center;animation:in .5s ease both}
.logo{position:relative;width:96px;height:96px;margin:0 auto 26px}
.logo img{position:absolute;inset:14px;width:68px;height:68px;border-radius:18px;box-shadow:0 14px 34px -12px color-mix(in srgb,var(--acc) 70%,transparent)}
.logo svg{position:absolute;inset:0;width:96px;height:96px;animation:spin 1.4s linear infinite}
.logo circle{fill:none;stroke:var(--acc);stroke-width:3.5;stroke-linecap:round;stroke-dasharray:70 230}
.logo .track{stroke:var(--line);stroke-dasharray:none}
.err .logo svg{animation:none}.err .logo circle:not(.track){stroke:var(--err);stroke-dasharray:none}
.done .logo svg{animation:none}.done .logo circle:not(.track){stroke:var(--ok);stroke-dasharray:none;transition:stroke .3s}
h1{font-size:1.5rem;font-weight:800;margin:0 0 4px;letter-spacing:-.01em}
.sub{color:var(--ink2);margin:0 0 22px;min-height:1.5em}
.bar{height:6px;border-radius:99px;background:var(--line);overflow:hidden;margin:0 auto 18px;width:220px}
.bar i{display:block;height:100%;width:40%;border-radius:99px;background:var(--acc);animation:slide 1.2s ease-in-out infinite}
.done .bar i{width:100%;animation:none;background:var(--ok);transition:width .3s}
.err .bar i{width:100%;animation:none;background:var(--err)}
ul{list-style:none;margin:0 auto;padding:0;text-align:left;width:fit-content;max-width:100%;font-size:.86rem;color:var(--ink2)}
li{display:flex;gap:9px;align-items:center;padding:3px 0;animation:in .3s ease both}
li b{font-weight:500;color:var(--ink)}li span{margin-left:auto;padding-left:16px;font-variant-numeric:tabular-nums}
.d{width:16px;height:16px;border-radius:50%;flex:none;display:grid;place-items:center;border:2px solid var(--acc);border-right-color:transparent;animation:spin .8s linear infinite}
li.ok .d{animation:none;border:0;background:var(--ok)}
li.ok .d::after{content:"";width:6px;height:3px;border:2px solid #fff;border-top:0;border-right:0;transform:translateY(-1px) rotate(-45deg)}
pre{white-space:pre-wrap;text-align:left;font-size:.8rem;background:var(--card);border:1px solid var(--line);border-radius:12px;padding:12px;color:var(--err);margin-top:16px}
.foot{margin-top:22px;font-size:.78rem;color:var(--ink2)}
@keyframes spin{to{transform:rotate(360deg)}}
@keyframes slide{0%{transform:translateX(-110%)}100%{transform:translateX(260%)}}
@keyframes in{from{opacity:0;transform:translateY(6px)}to{opacity:1;transform:none}}
@media (prefers-reduced-motion:reduce){*{animation-duration:0s!important}}
</style></head>
<body><div class="box" id="box">
  <div class="logo"><svg viewBox="0 0 96 96"><circle class="track" cx="48" cy="48" r="45"/><circle cx="48" cy="48" r="45"/></svg>
    <img src="/static/icon.svg" alt=""></div>
  <h1>smart-scan</h1>
  <p class="sub" id="sub">Controller startet …</p>
  <div class="bar"><i></i></div>
  <ul id="steps"></ul>
  <pre id="err" hidden></pre>
  <div class="foot" id="foot">Die Seite lädt automatisch, sobald alles bereit ist.</div>
</div>
<script>
var box=document.getElementById('box'),sub=document.getElementById('sub'),ul=document.getElementById('steps'),
    errEl=document.getElementById('err'),foot=document.getElementById('foot'),fails=0;
function fmt(s){return s<60?s.toFixed(s<10?1:0).replace('.',',')+' s':Math.floor(s/60)+':'+String(Math.round(s%60)).padStart(2,'0')+' min'}
function render(d){
  ul.innerHTML='';
  (d.steps||[]).forEach(function(s){var li=document.createElement('li');if(s.done!==null)li.className='ok';
    li.innerHTML='<i class="d"></i><b></b><span></span>';li.querySelector('b').textContent=s.text;
    li.querySelector('span').textContent=s.done!==null?fmt(s.done-s.at):fmt(d.elapsed-s.at);ul.appendChild(li)});
  if(d.error){box.className='err';sub.textContent='Start fehlgeschlagen';errEl.hidden=false;errEl.textContent=d.error;
    foot.textContent='Details im Container-Log (docker compose logs controller).';return false}
  if(d.ready){box.className='done';sub.textContent='Bereit';setTimeout(function(){location.reload()},350);return false}
  sub.textContent=d.step+' …';return true}
function poll(){fetch('/boot/status',{cache:'no-store'}).then(function(r){
    // Kommt kein JSON vom Ladebildschirm mehr, läuft schon die richtige App (oder der Container startet neu)
    if(r.status===404){location.reload();return}
    return r.json().then(function(d){fails=0;if(render(d))setTimeout(poll,600)})})
  .catch(function(){fails++;sub.textContent='Warte auf den Controller …';setTimeout(poll,Math.min(5000,600*fails))})}
poll();
</script></body></html>
"""
