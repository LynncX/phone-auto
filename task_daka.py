#!/usr/bin/env python3
"""智慧学工 平安打卡 任务脚本 (任务函数范型).

背景: 2026-12-04 模型层对齐后重构, 取代 traces/demo1/replay_zhxg.py 的转移表写法.
每个任务函数 = run_task 循环 + 自带完成判据; 登录() 作为子任务被嵌套调用.
用法: pixi run python task_daka.py [--serial 10.169.143.175:5555] [--dry]
依赖: 本项目 pixi env (paddleocr), YOLO 走 0-ai-research env 子进程
"""
import argparse
from pathlib import Path
from auto_core import (run_task, click_text, click_icon, scroll_down,
                       pull_down, pkg_is, has_text, lacks_text, all_of, log)

SERIAL = "10.169.143.175:5555"
QQ = "com.tencent.mobileqq"
ASSET = Path(__file__).resolve().parent / "traces/demo1"

# ---------- 页面判据 (合取: pkg + 区分性信号, 目标按钮文字不作页面判据) ----------

P_LOGIN = all_of(pkg_is(QQ), has_text("统一身份认证登录"))
P_PANEL = all_of(pkg_is(QQ), has_text("小程序"))           # QQ 下拉小程序面板
P_ZHXG_HOME = all_of(pkg_is(QQ), has_text("服务大厅"), lacks_text("所有服务"))
P_HALL = all_of(pkg_is(QQ), has_text("所有服务"))          # 服务大厅页
P_DAKA_PAGE = all_of(pkg_is(QQ), has_text("可打卡时间"))
P_QQMAIN = pkg_is(QQ)                                      # 兜底: 其他 QQ 页面


def _done_daka(s):
    """完成: 见到'打卡成功', 或打卡页无'立即打卡'按钮(今日已打卡)"""
    return s.has_text("打卡成功") or (P_DAKA_PAGE(s) and not s.has_text("立即打卡"))


# ---------- 任务函数 ----------

def denglu(serial):
    """登录子任务: 勾选协议 -> 点击登录. 完成 = 进入小程序首页."""
    rules = [
        (all_of(P_LOGIN, has_text("我已阅读并同意")),
         lambda s: click_text(serial, s, "我已阅读并同意")),
        (P_LOGIN, lambda s: click_text(serial, s, "统一身份认证登录")),
    ]
    return run_task(serial, "登录", rules, has_text("服务大厅"), timeout=60)


def pingan_daka(serial):
    """平安打卡主任务. 完成 = 打卡成功 / 今日已打卡."""
    def open_zhxg(s):
        ok, msg = click_text(serial, s, "中南大学智慧学工")
        if not ok:
            ok, msg = click_icon(serial, s, ASSET / "icon_zhxg.png")
        return ok, msg

    def open_daka(s):
        ok, msg = click_text(serial, s, "平安打卡")
        if not ok:
            ok, msg = click_icon(serial, s, ASSET / "icon_daka.png")
        return ok, msg

    rules = [
        # 有按钮就点 (优先级最高)
        (all_of(P_DAKA_PAGE, has_text("立即打卡")),
         lambda s: click_text(serial, s, "立即打卡")),
        # 服务大厅: 点平安打卡卡片, 点不到先滚动
        (P_HALL, open_daka),
        (P_HALL, lambda s: (scroll_down(serial), (True, "scroll_down"))[1]),
        # 小程序首页: 进服务大厅
        (P_ZHXG_HOME, lambda s: click_text(serial, s, "服务大厅")),
        # 登录页 -> 嵌套子任务
        (P_LOGIN, lambda s: (denglu(serial) == 0, "子任务:登录")[1]),
        # 小程序面板: 开智慧学工 (文字优先, 图标兜底)
        (P_PANEL, open_zhxg),
        # QQ 其他页面: 下拉呼出面板
        (P_QQMAIN, lambda s: (pull_down(serial), (True, "pull_down"))[1]),
    ]
    return run_task(serial, "平安打卡", rules, _done_daka, timeout=180)


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description="智慧学工 平安打卡 自动化")
    ap.add_argument("--serial", default=SERIAL)
    ap.add_argument("--dry", action="store_true", help="仅采集当前屏幕并打印, 不执行")
    args = ap.parse_args()
    if args.dry:
        from auto_core import ScreenState
        s = ScreenState(args.serial)
        print(s.desc())
        for name, p in [("login", P_LOGIN), ("panel", P_PANEL),
                        ("zhxg_home", P_ZHXG_HOME), ("hall", P_HALL),
                        ("daka", P_DAKA_PAGE)]:
            print(f"  {name}: {p(s)}")
    else:
        raise SystemExit(pingan_daka(args.serial))
