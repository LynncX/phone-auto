#!/usr/bin/env python3
"""phone-auto 模型层: ScreenState / Locator / 动作原语 / 任务循环.

背景: 2026-12-04 模型层对齐结论 (会话 m00645/m00650):
- ScreenState = a11y + 截图 + yolo/ocr 惰性识别结果 (None=未做)
- Locator: 语义(text: a11y→ocr) 与 图标(yolo 框内局部模板匹配) 两种形态
- 全屏滑窗模板匹配已废弃; 任务 = 自带完成判据的 判断→动作 循环, 可嵌套
- 无常驻进程: OCR 同进程懒加载(本 env), YOLO 子进程(0-ai-research env)
用法: 被 task_*.py 脚本 import; 单测: pixi run python auto_core.py --serial <adb>
"""
import json, re, subprocess, time, argparse
from pathlib import Path

ADB_SERIAL = "10.169.143.175:5555"
YOLO_ENV = "/mnt/dataDisk/0-ai-research/pixi.toml"
_here = Path(__file__).resolve().parent
YOLO_DET = _here / "traces/demo1/yolo_detect.py"
YOLO_MODEL = _here / "models/android_ui_detection_yolov8/best.pt"


def sh(serial, *args, timeout=20):
    return subprocess.run(["adb", "-s", serial, *args],
                          capture_output=True, timeout=timeout)


def log(msg):
    print(f"[{time.strftime('%H:%M:%S')}] {msg}", flush=True)


# ---------- ScreenState: 屏幕语义读数, 判断的唯一真值来源 ----------

class ScreenState:
    def __init__(self, serial=ADB_SERIAL):
        self.serial = serial
        self.ts = time.time()
        self.a11y_xml = ""
        self.meta = ""
        d = sh(serial, "shell", "uiautomator", "dump", "/sdcard/_rp.xml")
        if b"dumped" in d.stderr + d.stdout:
            self.a11y_xml = sh(serial, "shell", "cat", "/sdcard/_rp.xml").stdout.decode(errors="ignore")
        f = sh(serial, "shell", "dumpsys", "window").stdout.decode(errors="ignore")
        m = [l for l in f.splitlines() if "mCurrentFocus" in l]
        self.meta = m[0] if m else ""
        # 惰性字段: 用到才算, 算过就缓存
        self._shot_path = None      # str, 截图文件
        self._yolo = None           # [{"cls","conf","xyxy"}...]
        self._yolo_done = False
        self._ocr = None            # [{"text","conf","box":[x1,y1,x2,y2]}...]
        self._ocr_done = False

    @property
    def pkg(self):
        m = re.search(r"u0 ([^\s]+?)/", self.meta)
        return m.group(1) if m else ""

    @property
    def texts(self):
        return set(re.findall(r' text="([^"]+)"', self.a11y_xml))

    def has_text(self, t):
        return t in self.texts

    def text_nodes(self, t):
        """a11y 中 text 恰为 t 的节点 bounds 列表 [(x1,y1,x2,y2)...]"""
        return [tuple(map(int, b)) for b in re.findall(
            rf' text="{re.escape(t)}"[^>]*? bounds="\[(\d+),(\d+)\]\[(\d+),(\d+)\]"',
            self.a11y_xml)]

    def screenshot(self):
        if self._shot_path is None:
            p = f"/tmp/_auto_{int(self.ts*1000)}.png"
            Path(p).write_bytes(sh(self.serial, "exec-out", "screencap", "-p",
                                   timeout=20).stdout)
            self._shot_path = p
        return self._shot_path

    @property
    def yolo(self):
        if not self._yolo_done:
            self._yolo_done = True
            r = subprocess.run(
                ["pixi", "run", "--manifest-path", YOLO_ENV, "python",
                 str(YOLO_DET), self.screenshot(), "--conf", "0.4",
                 "--model", str(YOLO_MODEL)],
                capture_output=True, timeout=180)
            if r.returncode != 0:
                raise RuntimeError(f"yolo_detect failed: {r.stderr.decode()[-300:]}")
            self._yolo = json.loads(r.stdout.strip().splitlines()[-1])
        return self._yolo

    @property
    def ocr(self):
        if not self._ocr_done:
            self._ocr_done = True
            if not hasattr(ScreenState, "_ocr_engine"):
                from rapidocr_onnxruntime import RapidOCR
                ScreenState._ocr_engine = RapidOCR()
            res, _ = ScreenState._ocr_engine(self.screenshot())
            res = res or []                # 无文字时 RapidOCR 返回 None
            # res: [[box(4x2角点), text, conf]...]
            self._ocr = [{
                "text": r[1], "conf": float(r[2]),
                "box": [int(min(p[0] for p in r[0])), int(min(p[1] for p in r[0])),
                        int(max(p[0] for p in r[0])), int(max(p[1] for p in r[0]))]
            } for r in res]
        return self._ocr
    def desc(self):
        return f"pkg={self.pkg} texts={sorted(self.texts)[:8]}"


# ---------- Locator: 语义目标或参考图 -> 屏幕坐标 ----------

def find_text(state, text, nth=1):
    """定位文字: a11y 精确匹配优先, 其次 OCR(包含式). nth=第几个命中(去重消解).
    返回 (x, y) 中心坐标 或 None."""
    boxes = state.text_nodes(text)
    src = "a11y"
    if not boxes:
        boxes = [(b[0], b[1], b[2], b[3]) for b in
                 (o["box"] for o in state.ocr if text in o["text"] and o["conf"] > 0.6)]
        src = "ocr"
    if len(boxes) < nth:
        return None
    x1, y1, x2, y2 = boxes[nth - 1]
    log(f"  find_text({text!r},nth={nth}) via {src} @ ({(x1+x2)//2},{(y1+y2)//2})")
    return (x1 + x2) // 2, (y1 + y2) // 2


def find_icon(state, ref_crop, thresh=0.7):
    """图标定位: 对 yolo 框逐个截取局部图与参考图匹配, 点最佳命中.
    ref_crop 必须来自录制时 yolo 框的截取. 返回 (x,y) 或 None."""
    import cv2, numpy as np
    tpl = cv2.imread(str(ref_crop), cv2.IMREAD_GRAYSCALE)
    img = cv2.imdecode(np.frombuffer(Path(state.screenshot()).read_bytes(),
                                     np.uint8), cv2.IMREAD_GRAYSCALE)
    if tpl is None or img is None:
        raise RuntimeError("find_icon: 截图/参考图读取失败")
    best = (0.0, None)
    for b in state.yolo:
        x1, y1, x2, y2 = map(int, b["xyxy"])
        crop = img[y1:y2, x1:x2]
        if crop.shape[0] < tpl.shape[0] or crop.shape[1] < tpl.shape[1]:
            continue
        res = cv2.matchTemplate(crop, tpl, cv2.TM_CCOEFF_NORMED)
        c = float(res.max())
        if c > best[0]:
            my, mx = np.unravel_index(res.argmax(), res.shape)
            best = (c, (x1 + mx + tpl.shape[1] // 2, y1 + my + tpl.shape[0] // 2))
    if best[1] is None or best[0] < thresh:
        log(f"  find_icon({Path(ref_crop).name}): 最佳 conf={best[0]:.2f} < {thresh}")
        return None
    log(f"  find_icon({Path(ref_crop).name}) @ {best[1]} conf={best[0]:.2f}")
    return best[1]


# ---------- 动作原语 ----------

def tap(serial, xy, settle=2.0):
    sh(serial, "shell", "input", "tap", str(xy[0]), str(xy[1]))
    time.sleep(settle)


def scroll_down(serial):
    """内容向下滚 = 手指自下向上滑"""
    sh(serial, "shell", "input", "swipe", "540", "1800", "540", "600", "400")
    time.sleep(1.5)


def pull_down(serial):
    """自上向下拉, QQ 呼出小程序面板"""
    sh(serial, "shell", "input", "swipe", "540", "600", "540", "1800", "400")
    time.sleep(3)


def click_text(serial, state, text, nth=1):
    xy = find_text(state, text, nth)
    if xy is None:
        return False, f"click_text({text!r}): 未命中"
    tap(serial, xy)
    return True, f"clicked text {text!r}"


def click_icon(serial, state, ref_crop, thresh=0.7):
    xy = find_icon(state, ref_crop, thresh)
    if xy is None:
        return False, f"click_icon({Path(ref_crop).name}): 未命中"
    tap(serial, xy)
    return True, f"clicked icon {Path(ref_crop).name}"


# ---------- 任务循环: 判断→动作, 自带完成判据, 可嵌套 ----------

def run_task(serial, name, rules, done, timeout=120, settle=2.0):
    """rules: [(pred, action_fn)] 有序条件表, action_fn(state)->(ok,msg);
    done: 完成谓词; 全部条件不命中则如实记 FAIL. 返回 0/1."""
    log(f"▶ 任务 {name}")
    deadline = time.time() + timeout
    step = 0
    while time.time() < deadline:
        state = ScreenState(serial)
        if done(state):
            log(f"✔ {name} 完成")
            return 0
        for pred, act in rules:
            try:
                hit = pred(state)
            except Exception as e:
                log(f"  谓词异常: {e}")
                continue
            if hit:
                ok, msg = act(state)
                log(f"  step{step}: {msg}" + ("" if ok else " [FAIL]"))
                break
        else:
            log(f"  step{step}: 未识别状态: {state.desc()}")
            time.sleep(settle)
            continue
        step += 1
    log(f"✘ {name} 超时({timeout}s)")
    return 1


# ---------- 谓词组合助手 ----------

def pkg_is(p):
    return lambda s: s.pkg == p


def has_text(t):
    return lambda s: s.has_text(t)


def lacks_text(t):
    return lambda s: not s.has_text(t)


def all_of(*preds):
    return lambda s: all(p(s) for p in preds)


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description="ScreenState 采集自检")
    ap.add_argument("--serial", default=ADB_SERIAL)
    ap.add_argument("--ocr", action="store_true", help="附带跑一次 OCR")
    args = ap.parse_args()
    s = ScreenState(args.serial)
    print(json.dumps({"pkg": s.pkg, "texts": sorted(s.texts),
                      "shot": s.screenshot()}, ensure_ascii=False, indent=1))
    if args.ocr:
        print(json.dumps(s.ocr, ensure_ascii=False)[:800])
