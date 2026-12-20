"""
The attendant's ear and hand: a page on the Pi, opened on a phone or laptop on the
same network, that plays what the seeker says and what the Entity answers, live,
into the attendant's earphones, and ends the ritual with one held button.

The seeker is heard while the microphone is open (the prayer and each question);
the Entity, its bells and its echo-less voice as they leave the Pi's speaker. Ending
it is the same as the attendant's key (q): in the dialogue the Entity leaves of its
own accord with its farewell and the bells; before it has come, at once, with one bell.

  MONITOR_PORT=8080   the page's port (unset: no page)
  MONITOR_KEY=…       a word the page's address must carry: http://<pi>:8080/?key=…

Open http://<the Pi's address>:<port>/?key=<key>, tap Listen once (a browser plays
nothing before a tap), and keep the screen awake. Only for a private network.
"""

from __future__ import annotations

import os
import queue
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

import numpy as np

PORT = int(os.getenv("MONITOR_PORT", "0") or 0)
KEY = os.getenv("MONITOR_KEY", "")

RATE = 16000
FRAME = RATE // 20              # 50 ms
MAX_BACKLOG = RATE              # never fall more than a second behind

_lock = threading.Lock()
_seeker = np.zeros(0, dtype="float32")
_entity = np.zeros(0, dtype="float32")
_listeners: set[queue.Queue] = set()
_fifo: str | None = None


def _to_rate(chunk: np.ndarray, rate: int) -> np.ndarray:
    mono = np.asarray(chunk, dtype="float32").reshape(-1)
    if rate == RATE or len(mono) == 0:
        return mono
    n = max(1, int(round(len(mono) * RATE / rate)))
    return np.interp(np.linspace(0, len(mono) - 1, n), np.arange(len(mono)), mono).astype("float32")


def _add(which: str, chunk: np.ndarray, rate: int) -> None:
    global _seeker, _entity
    if not PORT or not _listeners:
        return
    samples = _to_rate(chunk, rate)
    with _lock:
        if which == "seeker":
            _seeker = np.concatenate([_seeker, samples])[-MAX_BACKLOG:]
        else:
            _entity = np.concatenate([_entity, samples])[-MAX_BACKLOG:]


def heard(chunk: np.ndarray, rate: int) -> None:
    # The seeker, as the microphone hears them.
    _add("seeker", chunk, rate)


def spoken(chunk: np.ndarray, rate: int) -> None:
    # The Entity and the bells, as they leave the speaker.
    _add("entity", chunk, rate)


def _mix() -> None:
    # Every 50 ms, one frame of both, summed: silence too, so the player never starves.
    global _seeker, _entity
    next_at = time.monotonic()
    while True:
        next_at += FRAME / RATE
        time.sleep(max(0.0, next_at - time.monotonic()))
        with _lock:
            a, _seeker = _seeker[:FRAME], _seeker[FRAME:]
            b, _entity = _entity[:FRAME], _entity[FRAME:]
        frame = np.zeros(FRAME, dtype="float32")
        frame[:len(a)] += a
        frame[:len(b)] += b
        pcm = (np.clip(frame, -1.0, 1.0) * 32767).astype("<i2").tobytes()
        for q in list(_listeners):
            try:
                q.put_nowait(pcm)
            except queue.Full:
                pass   # a listener fallen behind skips a frame rather than lagging


def _end() -> bool:
    # The attendant's hand: the same letter as the key, through the button's pipe.
    if _fifo is None or not os.path.exists(_fifo):
        return False
    fd = os.open(_fifo, os.O_WRONLY | os.O_NONBLOCK)
    try:
        os.write(fd, b"q")
    finally:
        os.close(fd)
    return True


PAGE = """<!doctype html><html lang="ja"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>心鏡</title><style>
body{margin:0;background:#000;color:#666;font-family:sans-serif;height:100vh;display:flex;
flex-direction:column;align-items:center;justify-content:center;gap:12vh}
button{border:0;border-radius:50%;width:60vmin;height:60vmin;font-size:6vmin;color:#ccc}
#listen{background:#222;width:40vmin;height:40vmin}
#end{background:#3a0000;position:relative;overflow:hidden}
#fill{position:absolute;left:0;bottom:0;width:100%;height:0;background:#900}
#end span{position:relative}#s{font-size:3.5vmin}
</style></head><body>
<button id="listen">聴く</button>
<button id="end"><div id="fill"></div><span>長押しで終了</span></button>
<div id="s"></div>
<script>
const key=new URLSearchParams(location.search).get('key')||'';
const s=document.getElementById('s');let ctx,t=0;
async function listen(){
  ctx=ctx||new AudioContext();await ctx.resume();
  document.getElementById('listen').style.display='none';
  for(;;){try{
    s.textContent='';const r=await fetch('stream?key='+encodeURIComponent(key));
    const rd=r.body.getReader();let left=new Uint8Array(0);
    for(;;){const {value,done}=await rd.read();if(done)break;
      const b=new Uint8Array(left.length+value.length);b.set(left);b.set(value,left.length);
      const n=b.length>>1;left=b.slice(n*2);const i16=new Int16Array(b.buffer,0,n);
      const buf=ctx.createBuffer(1,n,16000);const ch=buf.getChannelData(0);
      for(let k=0;k<n;k++)ch[k]=i16[k]/32768;
      const src=ctx.createBufferSource();src.buffer=buf;src.connect(ctx.destination);
      const now=ctx.currentTime;if(t<now+0.05||t>now+1)t=now+0.2;src.start(t);t+=buf.duration;}
  }catch(e){}s.textContent='再接続中…';await new Promise(r=>setTimeout(r,1000));}
}
document.getElementById('listen').onclick=listen;
const end=document.getElementById('end'),fill=document.getElementById('fill');let h;
function down(e){e.preventDefault();fill.style.transition='height 1.5s linear';fill.style.height='100%';
  h=setTimeout(async()=>{const r=await fetch('end?key='+encodeURIComponent(key),{method:'POST'});
  s.textContent=r.ok?'終了しました':'届きませんでした';up();},1500);}
function up(){clearTimeout(h);fill.style.transition='none';fill.style.height='0';}
end.addEventListener('pointerdown',down);['pointerup','pointerleave','pointercancel'].forEach(x=>end.addEventListener(x,up));
</script></body></html>"""


class _Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.0"   # the stream simply runs until the connection closes

    def _allowed(self) -> bool:
        given = parse_qs(urlparse(self.path).query).get("key", [""])[0]
        if not KEY or given != KEY:
            self.send_error(403)
            return False
        return True

    def do_GET(self) -> None:
        path = urlparse(self.path).path
        if not self._allowed():
            return
        if path == "/":
            body = PAGE.encode()
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
        elif path == "/stream":
            self.send_response(200)
            self.send_header("Content-Type", "application/octet-stream")
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            q: queue.Queue = queue.Queue(maxsize=40)
            _listeners.add(q)
            print("  [the attendant listens]")
            try:
                while True:
                    self.wfile.write(q.get())
            except (BrokenPipeError, ConnectionResetError, OSError):
                pass
            finally:
                _listeners.discard(q)
                print("  [the attendant stopped listening]")
        else:
            self.send_error(404)

    def do_POST(self) -> None:
        if urlparse(self.path).path != "/end":
            self.send_error(404)
            return
        if not self._allowed():
            return
        ok = _end()
        self.send_response(200 if ok else 503)
        self.send_header("Content-Length", "0")
        self.end_headers()

    def log_message(self, *_args) -> None:
        pass   # the operator's terminal is for the ritual


def serve(fifo: str) -> None:
    # The page, on threads of its own, for as long as the program runs.
    global _fifo
    if not PORT:
        return
    if not KEY:
        raise RuntimeError("MONITOR_KEY must be set when MONITOR_PORT is enabled")
    _fifo = fifo
    server = ThreadingHTTPServer(("0.0.0.0", PORT), _Handler)
    server.daemon_threads = True
    threading.Thread(target=server.serve_forever, daemon=True).start()
    threading.Thread(target=_mix, daemon=True).start()
    print(f"  [the attendant's page: port {PORT}{' (keyed)' if KEY else ''}]")
