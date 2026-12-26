"""Render a desktop layout using the live variables a code-buddy hub is pushing.

Reads http://127.0.0.1:17890/status (the hub behind `code-buddy agent serve`),
builds the same flat `{{var}}` map the CLI sends to the device, and renders the
layout with preview_layout.py. The output should match what is on the panel,
so it doubles as a checklist when comparing against a photo of the real screen.

Usage:
    python preview_layout_live.py plugins/desktop2_agent --out live.png [--scale 3]
"""
import argparse
import json
import urllib.request
from pathlib import Path

import preview_layout as pl
from PIL import Image


def fetch_vars(url):
    with urllib.request.urlopen(url, timeout=5) as r:
        status = json.loads(r.read().decode("utf-8"))
    items = status.get("items", [])
    elapsed = status.get("elapsed", {})

    def fmt(sec):
        m, s = divmod(int(sec), 60)
        return f"{m}m{s:02d}s"

    total = len(items)
    urgent = sum(1 for t in items if t.get("urgent") == "1")
    running = sum(1 for t in items if t.get("status") == "running")
    if urgent:
        pill, pill_urgent = f"! 需处理 {urgent}", "1"
        meta = f"执行中 {running} · 共 {total} 任务" if running else f"共 {total} 项任务"
    elif running:
        pill, pill_urgent, meta = f"执行中 {running}", "0", "全部运行正常"
    elif total:
        pill, pill_urgent, meta = f"已完成 {total}", "0", "暂无待处理项"
    else:
        pill, pill_urgent, meta = "空闲监听中", "0", "等待 Agent 任务事件"

    counts = {}
    for t in items:
        counts[t["agent"]] = counts.get(t["agent"], 0) + 1
    names = {"codex": "Codex", "agy": "AGY", "zcode": "ZCode", "claude": "Claude", "dsh": "DSH", "obf": "OBF"}
    if total == 0:
        footer_left = "Hooks 就绪 · 按需推送"
    else:
        footer_left = "  ".join(f"{names.get(a, a)} {n}" for a, n in counts.items())
    if urgent:
        footer_right = f"请回桌面处理 {urgent} 项"
    elif running:
        footer_right = "自动监控中"
    else:
        footer_right = "全部就绪"

    vars_ = {
        "hub.online": "1",
        "agent.summary_pill": pill, "agent.summary_urgent": pill_urgent, "agent.summary_meta": meta,
        "agent.footer_left": footer_left, "agent.footer_right": footer_right,
        "items.count": str(total), "items.has_any": "1" if items else "0",
        "page.index": "1", "page.count": "1", "page.label": "1/1", "page.multi": "0",
        "time.hhmm": status.get("time_hhmm", "--:--"),
    }
    for i in range(8):
        p = f"item.{i}."
        if i < len(items):
            t = items[i]
            sec = elapsed.get(t["id"], t.get("elapsed_sec", 0))
            vars_.update({
                p + "present": "1", p + "agent": t["agent"], p + "title": t["title"],
                p + "detail": t["detail"], p + "status": t["status"],
                p + "status_label": t["status_label"], p + "elapsed": fmt(sec),
                p + "urgent": t.get("urgent", "0"), p + "filled": t.get("filled", "0"),
            })
        else:
            vars_[p + "present"] = "0"
    return vars_, status


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("plugin_dir")
    ap.add_argument("--out", required=True)
    ap.add_argument("--scale", type=int, default=3)
    ap.add_argument("--url", default="http://127.0.0.1:17890/status")
    ap.add_argument("--time", default="", help="HH:MM to draw in the clock corner")
    args = ap.parse_args()

    root = Path(__file__).resolve().parent.parent.parent
    fonts = pl.load_fonts(root)
    pdir = Path(args.plugin_dir)
    layout = json.loads((pdir / "layout.json").read_text(encoding="utf-8"))
    assets = {p.stem: Image.open(p).convert("L") for p in (pdir / "assets").glob("*.png")}

    vars_, status = fetch_vars(args.url)
    if args.time:
        vars_["time.hhmm"] = args.time
    r = pl.render(layout, fonts, assets, dict(vars_, _tag="live"))
    im = r.img.convert("L").resize((pl.W * args.scale, pl.H * args.scale), Image.NEAREST)
    im.save(args.out)
    print(f"items on hub: {len(status.get('items', []))}")
    for i, t in enumerate(status.get("items", [])[:4]):
        print(f"  [{i}] {t['agent']:6s} {t['status']:8s} {t['status_label']}  {t['title'][:40]}")
    for w in r.warnings:
        print(f"  ! {w}")
    print(f"saved {args.out}")


if __name__ == "__main__":
    main()
