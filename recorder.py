#!/usr/bin/env python3
"""GUI 录制器 v2: 采集 ScreenState + 录制触摸动作 (getevent 流).

背景: 2026-12-04 模型层对齐结论 — 录制要产出 完整ScreenState(截图+a11y, yolo/ocr由
分析脚本离线补) + 状态转移动作(tap/swipe 坐标), 供 analyze_trace.py 反解成语义动作.
时间: 2026-12-04  基于 traces/demo1/recorder.py v1 扩展
用法: pixi run python recorder.py [--port 8765] [--out traces/demo2]
     浏览器开 http://localhost:8765 ; 「采集」存一帧; 「动作录制」开关捕获手机触摸.
"""
import json, subprocess, time, hashlib, argparse, threading, re
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

ADB = "adb"
SERIAL = "10.169.143.175:5555"


def sh(*args, timeout=15):
    return subprocess.run([ADB, "-s", SERIAL, *args],
                          capture_output=True, timeout=timeout)


def capture(out: Path, idx: int) -> dict:
    ts = time.time()
    shot = out / f"shot_{idx:03d}.png"
    shot.write_bytes(sh("exec-out", "screencap", "-p", timeout=20).stdout)
    xml = sh("shell", "uiautomator", "dump", "/sdcard/_rec.xml", timeout=20)
    xml_bytes = b""
    if b"dumped" in xml.stderr + xml.stdout:
        xml_bytes = sh("shell", "cat", "/sdcard/_rec.xml").stdout
    focus = sh("shell", "dumpsys", "window").stdout.decode(errors="ignore")
    cur = [l for l in focus.splitlines() if "mCurrentFocus" in l]
    state = {
        "ts": ts,
        "idx": idx,
        "meta": cur[0].strip() if cur else "",
        "shot": shot.name,
        "shot_sha1": hashlib.sha1(shot.read_bytes()).hexdigest()[:12],
        "a11y_node_count": xml_bytes.count(b"<node"),
        "a11y_xml": xml_bytes.decode(errors="ignore"),
        "ocr": None, "yolo": None,   # 离线由 analyze_trace.py 补
    }
    (out / f"state_{idx:03d}.json").write_text(
        json.dumps(state, ensure_ascii=False, indent=1))
    return state

# ---------- 动作录制: getevent 流 -> tap/swipe 事件 ----------

class TouchRecorder:
    """后台线程读 adb getevent -tql, 聚合成动作写 actions.jsonl.
    坐标按触控设备 ABS_MT range 线性映射到屏幕分辨率 (1080x2400)."""

    def __init__(self, out: Path, serial: str):
        self.out, self.serial = out, serial
        self.proc = None
        self.thread = None
        self.active = False
        self.recent = []           # 最近动作, 供 UI 展示
        self.touch_dev = None
        self.x_max, self.y_max = 0, 0

    def _probe(self):
        """从 getevent -ilv 选触屏设备: 优先带 BTN_TOUCH+ABS_MT_TRACKING_ID 者"""
        r = subprocess.run([ADB, "-s", self.serial, "shell", "getevent", "-ilv"],
                           capture_output=True, timeout=15)
        cands = []                       # (score, dev, xmax, ymax) score高者优先
        dev, xmax, ymax = None, None, None
        feats = set()

        def flush():
            if dev and xmax and ymax:
                score = (("BTN_TOUCH" in feats) + ("ABS_MT_TRACKING_ID" in feats)) * 10
                cands.append((score, dev, xmax, ymax))

        for line in r.stdout.decode(errors="ignore").splitlines():
            m = re.search(r"add device \d+: (.+)", line)
            if m:                                   # 新设备段开始: 结算上一段
                flush()
                dev, xmax, ymax, feats = m.group(1), None, None, set()
            elif dev:
                if "ABS_MT_POSITION_X" in line and "max " in line:
                    xmax = int(line.split("max ")[1].split(",")[0], 10)
                elif "ABS_MT_POSITION_Y" in line and "max " in line:
                    ymax = int(line.split("max ")[1].split(",")[0], 10)
                else:
                    for f in ("BTN_TOUCH", "ABS_MT_TRACKING_ID"):
                        if f in line:
                            feats.add(f)
        flush()
        if not cands:
            return False
        score, dev, xmax, ymax = max(cands)
        self.touch_dev = dev.split("/")[-1]
        self.x_max, self.y_max = xmax, ymax
        print(f"touch device: {dev} range=({xmax},{ymax})", flush=True)
        return True

    def start(self):
        if self.active:
            return
        if not self._probe():
            raise RuntimeError("未找到多触点设备, 动作录制不可用")
        self.actions_path = self.out / "actions.jsonl"
        self.active = True
        self.proc = subprocess.Popen(
            [ADB, "-s", self.serial, "shell", "-tt", "getevent", "-tql",
             f"/dev/input/{self.touch_dev}"],
            stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
        self.thread = threading.Thread(target=self._safeloop, daemon=True)
        self.thread.start()

    def stop(self):
        self.active = False
        if self.proc:
            self.proc.terminate()
            self.proc = None

    def _emit(self, action):
        # 去重: 多槽触摸协议会对同一次触摸发多轮 BTN_TOUCH, 0.3s 内且位置相近者丢弃
        ap = self.out / "actions.jsonl"
        if ap.exists():
            lines = ap.read_text().splitlines()
            if lines:
                last = json.loads(lines[-1])
                dx = abs(action["from"][0] - last["from"][0])
                dy = abs(action["from"][1] - last["from"][1])
                if action["t"] - last["t"] < 0.3 and max(dx, dy) < 40:
                    return
        ap.open("a").write(json.dumps(action, ensure_ascii=False) + "\n")
        self.recent = ([action] + self.recent)[:8]

    def _safeloop(self):
        try:
            self._loop()
        except Exception:
            import traceback
            print("touch 录制线程崩溃:", traceback.format_exc(), flush=True)
            self.active = False

    def _loop(self):
        # 状态机: BTN_TOUCH down/up 之间聚合 ABS_MT_POSITION_X/Y
        # 注: -t 时间戳是设备开机秒, 与 epoch 不同轴; 动作时刻统一用 PC 收到时间
        down_t, last_xy = None, None
        path = []
        for raw in iter(self.proc.stdout.readline, b""):
            if not self.active:
                break
            try:
                line = raw.decode(errors="ignore").strip()
                m = re.match(r"\[\s*\S+\]\s+(?:\S+:\s+)?EV_(\w+)\s+(\w+)\s+(\S+)", line)
                if not m:
                    continue
            except Exception as e:
                print(f"touch 事件解析异常: {e}: {raw[:80]!r}", flush=True)
                continue
            typ, code, val = m.group(1), m.group(2), m.group(3)
            now = time.time()
            if typ == "KEY" and code == "BTN_TOUCH":
                pressed = val == "DOWN" or (val.isdigit() and int(val, 16) == 1)
                if pressed:
                    down_t, path = now, []
                elif down_t is not None:
                    if path and last_xy is not None:
                        (x0, y0), (x1, y1) = path[0], path[-1]
                        dt = now - down_t
                        if max(abs(x1 - x0), abs(y1 - y0)) < 60:
                            kind = "tap"
                        elif dt < 1.5:
                            kind = "swipe"
                        else:
                            kind = "drag"
                        self._emit({"t": down_t, "up_t": now, "kind": kind,
                                    "from": [x0, y0], "to": [x1, y1]})
                    down_t = None
            elif typ == "ABS" and code in ("ABS_MT_POSITION_X", "ABS_MT_POSITION_Y"):
                x = int(val, 16)
                if code == "ABS_MT_POSITION_X":
                    last_xy = [round(x * 1080 / self.x_max),
                               (last_xy or [0, 0])[1]]
                else:
                    last_xy = [(last_xy or [0, 0])[0],
                               round(x * 2400 / self.y_max)]
            elif typ == "SYN" and code == "SYN_REPORT":
                if down_t is not None and last_xy is not None:
                    path.append(last_xy)   # SYN 边界采样, X/Y 成对完整

# ---------- Web UI ----------

PAGE = """<!doctype html><meta charset=utf-8><title>GUI Recorder v2</title>
<style>body{font-family:monospace;background:#111;color:#ddd;margin:2em}
button{font-size:1.2em;padding:.5em 2em;cursor:pointer;margin-right:1em}
.row{margin:.6em 0;padding:.4em;border-left:3px solid #4a9}
.row.act{border-color:#e84}
#shot{max-width:360px;display:block;margin-top:1em}</style>
<h2>GUI Recorder v2 <span id=dev></span></h2>
<button onclick=rec()>● 采集 ScreenState</button>
<button id=tb onclick=toggle()>▶ 动作录制</button> <span id=st></span>
<img id=shot><div id=list></div>
<script>
let on=false;
async function rec(){
 st.textContent='采集中...';
 const r=await fetch('/rec',{method:'POST'}); const j=await r.json();
 st.textContent=JSON.stringify({idx:j.idx,nodes:j.a11y_node_count});
 shot.src='/shot/'+j.idx+'?t='+Date.now(); load();
}
async function toggle(){
 await fetch('/touch/'+(on?'off':'on'),{method:'POST'}); on=!on;
 tb.textContent=on?'■ 停止录制':'▶ 动作录制'; load();
}
async function load(){
 const r=await fetch('/list'); const j=await r.json();
 list.innerHTML=j.states.map(s=>`<div class=row>#${s.idx} ${s.meta}<br>
   nodes=${s.a11y_node_count} shot=${s.shot}</div>`).join('') +
  j.actions.map(a=>`<div class="row act">${a.kind} ${JSON.stringify(a.from)}→${JSON.stringify(a.to)} t=${a.t.toFixed(1)}</div>`).join('');
 dev.textContent='@'+location.port;
}
load(); setInterval(load,2000);
</script>"""


class H(BaseHTTPRequestHandler):
    def log_message(self, *a): pass
    def _send(self, code, body, ctype="application/json"):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        if ctype != "application/json":
            self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)
    def do_GET(self):
        out: Path = H.out
        if self.path == "/":
            self._send(200, PAGE.encode(), "text/html; charset=utf-8")
        elif self.path == "/list":
            states = [json.loads(p.read_text()) for p in
                      sorted(out.glob("state_*.json"))]
            states.reverse()
            actions = []
            ap = out / "actions.jsonl"
            if ap.exists():
                actions = [json.loads(l) for l in ap.read_text().splitlines() if l]
                actions.reverse()
            self._send(200, json.dumps({"states": states, "actions": actions},
                                       ensure_ascii=False).encode())
        elif self.path.startswith("/shot/"):
            idx = int(self.path.split("/")[-1].split("?")[0])
            p = out / f"shot_{idx:03d}.png"
            self._send(200, p.read_bytes() if p.exists() else b"", "image/png")
    def do_POST(self):
        if self.path == "/rec":
            H.idx += 1
            st = capture(H.out, H.idx)
            self._send(200, json.dumps(st, ensure_ascii=False).encode())
        elif self.path.startswith("/touch/"):
            on = self.path.endswith("on")
            try:
                H.touch.start() if on else H.touch.stop()
                self._send(200, b'{"ok":true}')
            except Exception as e:
                self._send(500, json.dumps({"ok": False, "error": str(e)}).encode())


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description="GUI 录制器 v2 (ScreenState+触摸动作)")
    ap.add_argument("--port", type=int, default=8765)
    ap.add_argument("--out", default=str(Path(__file__).resolve().parent / "traces/demo2"))
    ap.add_argument("--serial", default=SERIAL)
    args = ap.parse_args()
    SERIAL = args.serial
    out = Path(args.out); out.mkdir(parents=True, exist_ok=True)
    H.idx = len(sorted(out.glob("state_*.json")))
    H.out = out
    H.touch = TouchRecorder(out, SERIAL)
    print(f"recorder v2 -> {out} @ http://localhost:{args.port}")
    HTTPServer(("127.0.0.1", args.port), H).serve_forever()
