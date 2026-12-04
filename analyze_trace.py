#!/usr/bin/env python3
"""trace 分析: 离线补 yolo/ocr + 把触摸动作反解为语义动作.

背景: 2026-12-04 模型层对齐 — 录制只存 截图+a11y+动作坐标; 本脚本离线补算识别结果,
并将每个 tap 反解为 click(语义文本) 或 click_icon(yolo框截取的参考图), 输出 md 报告.
唯一性 (同屏重复文字/icon) 暂不消解, 标记 DUPLICATE 供人审.
时间: 2026-12-04
用法: pixi run python analyze_trace.py traces/demo2 [--report report.md]
依赖: 本项目 env (paddleocr), YOLO 走 0-ai-research env 子进程
"""
import json, subprocess, sys, argparse
from pathlib import Path

YOLO_ENV = "/mnt/dataDisk/0-ai-research/pixi.toml"
_root = Path(__file__).resolve().parent
YOLO_DET = _root / "traces/demo1/yolo_detect.py"
YOLO_MODEL = _root / "models/android_ui_detection_yolov8/best.pt"


def run_yolo(shot: Path):
    r = subprocess.run(
        ["pixi", "run", "--manifest-path", YOLO_ENV, "python",
         str(YOLO_DET), str(shot), "--conf", "0.4", "--model", str(YOLO_MODEL)],
        capture_output=True, timeout=180)
    if r.returncode != 0:
        raise RuntimeError(f"yolo failed: {r.stderr.decode()[-200:]}")
    return json.loads(r.stdout.strip().splitlines()[-1])


def run_ocr(shot: Path):
    from rapidocr_onnxruntime import RapidOCR
    global _ocr_engine
    try:
        _ocr_engine
    except NameError:
        _ocr_engine = RapidOCR()
    res, _ = _ocr_engine(str(shot))    # res: [[box(4x2角点), text, conf]...], 无文字时为 None
    res = res or []
    return [{
        "text": r[1], "conf": float(r[2]),
        "box": [int(min(p[0] for p in r[0])), int(min(p[1] for p in r[0])),
                int(max(p[0] for p in r[0])), int(max(p[1] for p in r[0]))]
    } for r in res]


def enrich(trace: Path):
    """为每个 state_*.json 补 ocr/yolo 并写回"""
    for p in sorted(trace.glob("state_*.json")):
        st = json.loads(p.read_text())
        shot = trace / st["shot"]
        if st.get("ocr") is None:
            print(f"ocr {st['shot']} ...", flush=True)
            st["ocr"] = run_ocr(shot)
        if st.get("yolo") is None:
            print(f"yolo {st['shot']} ...", flush=True)
            st["yolo"] = run_yolo(shot)
        p.write_text(json.dumps(st, ensure_ascii=False, indent=1))
    print("识别结果已写回 state_*.json")


def in_box(x, y, box, pad=8):
    x1, y1, x2, y2 = box
    return x1 - pad <= x <= x2 + pad and y1 - pad <= y <= y2 + pad


def resolve(trace: Path, action, states):
    """动作坐标 -> (语义描述, 参考图路径|None). 取动作时间前最近的一帧."""
    x, y = action["from"]
    prev = [s for s in states if s["ts"] <= action["t"]]
    if not prev:
        return "无动作前帧", None
    st = prev[-1]
    # 标注语义真值: OCR 读的渲染文字优先; a11y 的 text 可能是内部 ID/容器标签, 仅兜底
    def best_a11y():
        best = None  # (area, text)
        for m in __import__("re").finditer(
                r' text="([^"]+)"[^>]*? bounds="\[(\d+),(\d+)\]\[(\d+),(\d+)\]"',
                st["a11y_xml"]):
            t = m.group(1)
            box = list(map(int, m.groups()[1:]))
            if t and in_box(x, y, box):
                area = max(1, (box[2] - box[0]) * (box[3] - box[1]))
                if best is None or area < best[0]:
                    best = (area, t)
        return best
    # ocr: 候选=框边距离<=60 的文字框; 启发式: 框边距离桶(40px)小者先, 同桶取更短文字 (UI 标签 > 口号长句)
    def edge_dist(o):
        x1, y1, x2, y2 = o["box"]
        return max(x1 - x, 0, x - x2) + max(y1 - y, 0, y - y2)
    hit = [o for o in st.get("ocr") or []
           if o["conf"] > 0.8 and edge_dist(o) <= 60]
    if hit:
        o = min(hit, key=lambda o: (round(edge_dist(o) / 40), len(o["text"])))
        return f'click_ocr("{o["text"]}", state={st["idx"]})', None
    for b in st.get("yolo") or []:
        x1, y1, x2, y2 = map(int, b["xyxy"])
        if in_box(x, y, [x1, y1, x2, y2]):
            ref = trace / f"ref_icon_{st['idx']}_{x}_{y}.png"
            subprocess.run(["pixi", "run", "--manifest-path", YOLO_ENV, "python", "-c",
                            f"import cv2; img=cv2.imread({str(trace / st['shot'])!r}); "
                            f"cv2.imwrite({str(ref)!r}, img[{y1}:{y2}, {x1}:{x2}])"],
                           capture_output=True, timeout=60)
            return (f'click_icon(ref_icon={ref.name}, state={st["idx"]}) '
                    f'[box=({x1},{y1},{x2},{y2}) cls={b.get("cls","?")}]'), ref
    # a11y 最后兜底: 最小面积含点 text 节点
    b = best_a11y()
    if b:
        return f'click_text("{b[1]}", state={st["idx"]})', None
    return f"未识别目标 (state={st['idx']}, 无 ocr/yolo/a11y 命中)", None


def report(trace: Path, out_md: Path):
    states = [json.loads(p.read_text()) for p in sorted(trace.glob("state_*.json"))]
    ap = trace / "actions.jsonl"
    actions = [json.loads(l) for l in ap.read_text().splitlines() if l] if ap.exists() else []
    lines = ["# 录制分析报告", "", f"trace: `{trace}`  states={len(states)} actions={len(actions)}", ""]
    dup_counts = {}
    for a in actions:
        if a["kind"] != "tap":
            lines.append(f"- `{a['kind']}` {a['from']}→{a['to']} t={a['t']:.1f}  (原样保留)")
            continue
        desc, _ = resolve(trace, a, states)
        dup_counts[desc] = dup_counts.get(desc, 0) + 1
        lines.append(f"- tap({a['from'][0]},{a['from'][1]}) → {desc}")
    lines += ["", "## 唯一性检查 (同屏重复命中需人审)", ""]
    for d, c in dup_counts.items():
        if c > 1:
            lines.append(f"- DUPLICATE x{c}: {d}")
    if not any(v > 1 for v in dup_counts.values()):
        lines.append("- 无重复命中")
    out_md.write_text("\n".join(lines), encoding="utf-8")
    print(f"报告 -> {out_md}")


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description="trace 离线分析: 补识别+动作反解")
    ap.add_argument("trace", type=Path)
    ap.add_argument("--skip-enrich", action="store_true", help="跳过 yolo/ocr 补算")
    ap.add_argument("--report", type=Path, default=None)
    args = ap.parse_args()
    if not args.skip_enrich:
        enrich(args.trace)
    rpt = args.report or (args.trace / "report.md")
    report(args.trace, rpt)
