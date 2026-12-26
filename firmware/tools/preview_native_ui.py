"""Offline renderer for the firmware's hard-coded native screens.

preview_layout.py covers JSON plugin layouts; this mirrors the C++ draw code
for the status bar, Minus-One page and Settings screens so their coordinates
can be tuned before flashing. Each draw function is a line-by-line port of
the matching routine in note4_status_bar.cc / note4_minus_one_page.cc /
note4_settings_ui.cc — keep them in sync.

Usage:
    python preview_native_ui.py --out-dir <dir> [--scale 2] [--old]
"""
import argparse
import copy
import json
import re
import sys
from pathlib import Path

from PIL import Image, ImageDraw

sys.path.insert(0, str(Path(__file__).resolve().parent))
from preview_layout import W, H, Renderer, load_fonts  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent.parent
FONT_DIR = ROOT / "firmware" / "components" / "note4_ui" / "font"
ICON_H = ROOT / "firmware" / "components" / "note4_ui" / "status_bar_icons.h"

# Font roles. OLD = shipped firmware, NEW = Noto Sans SC migration.
OLD = {"label": "zh12", "title": "zh14", "value": "zh12", "body": "zh12"}
NEW = {"label": "zh16", "title": "zh18", "value": "zh16", "body": "zh16"}


def load_status_icons():
    """Rows are MSB-aligned in the low `k<Name>Width` bits; widths come from the
    k<Name>Width constants (bit_length() would mis-measure rows with a clear MSB)."""
    src = ICON_H.read_text(encoding="utf-8")
    widths = {m.group(1).lower(): int(m.group(2))
              for m in re.finditer(r"k(\w+)Width\s*=\s*(\d+)", src)}
    icons = {}
    for m in re.finditer(r"k(\w+)\[k\w+Height\]\s*=\s*\{([^}]*)\}", src, re.S):
        name, body = m.group(1), m.group(2)
        rows = [int(v, 16) for v in re.findall(r"0x([0-9A-Fa-f]+)", body)]
        if not rows:
            continue
        # Widths are per family (kWifiWidth covers kWifiStrong/Medium/...).
        fam = next((f for f in ("wifi", "ble", "cli") if name.lower().startswith(f)), None)
        if fam is None:
            continue  # kChargingBolt is only drawn while charging; not needed here
        w = widths[fam]
        assert all(r < (1 << w) for r in rows), f"{name}: row exceeds width {w}"
        icons[name] = (w, rows)
    return icons


class NativeRenderer(Renderer):
    def __init__(self, fonts, icons, roles, bold=False):
        super().__init__(fonts, {})
        self.icons = icons
        self.f = {k: fonts[v] for k, v in roles.items()}
        self.bold = bold

    def mask(self, x, y, rows, w, black=True):
        # Matches Note4Canvas::DrawMask32: bit (width-1-col) is column col.
        for ry, bits in enumerate(rows):
            for col in range(w):
                if (bits >> (w - 1 - col)) & 1:
                    self.pixel(x + col, y + ry, black)

    def icon(self, key, x, y, black=True):
        w, rows = self.icons[key]
        self.mask(x, y, rows, w, black)
        return w


def battery(r, x, y, pct, charging=False, full=False, missing=False):
    bw, bh = 23, 12
    r.hline(x + 2, y, bw - 4)
    r.hline(x + 2, y + bh - 1, bw - 4)
    r.vline(x, y + 2, bh - 4)
    r.vline(x + bw - 1, y + 2, bh - 4)
    for dx, dy in ((1, 1), (bw - 2, 1), (1, bh - 2), (bw - 2, bh - 2)):
        r.pixel(x + dx, y + dy, True)
    r.vline(x + 24, y + 4, 4)
    r.vline(x + 25, y + 5, 2)
    if missing:
        for i in range(5):
            r.pixel(x + 9 + i, y + 3 + i, True)
            r.pixel(x + 13 - i, y + 3 + i, True)
        return
    p = 100 if full else max(0, min(100, pct))
    fw = (p * 19 + 50) // 100
    if p > 0 and fw == 0:
        fw = 1
    if fw > 0:
        r.fill_rect(x + 2, y + 2, fw, bh - 4)


def status_bar(r, st, layout):
    """Port of Note4StatusBar::Render."""
    h = layout["height"]
    r.fill_rect(0, 0, W, h, False)
    r.hline(0, h - 1, W)
    label = r.f["label"]
    left_x = 10
    if st["page_count"] > 1:
        cy = layout["dot_cy"]
        for i in range(st["page_count"]):
            cx = left_x + i * 9 + 2
            if i == st["page"]:
                r.fill_rect(cx - 1, cy - 2, 3, 5)
                r.fill_rect(cx - 2, cy - 1, 5, 3)
            else:
                for d in ((0, 2), (1, 2), (2, 1), (2, 0), (2, -1), (1, -2), (0, -2), (-1, -2),
                          (-2, -1), (-2, 0), (-2, 1), (-1, 2)):
                    r.pixel(cx + d[0], cy + d[1], True)
        left_x += st["page_count"] * 9 + 6
    if st["left_label"]:
        r.text(left_x, layout["label_y"], st["left_label"], label)

    cur = W - 10
    bx = cur - 26
    full = bool(st.get("full"))
    battery(r, bx, layout["icon_y"] + 2, st["pct"], full=full)
    cur = bx - 5
    pct_s = f"{100 if full else st['pct']}%"
    pw = r.measure(pct_s, r.fonts["num15"])
    r.text(cur - pw, layout["pct_y"], pct_s, r.fonts["num15"])
    cur -= pw + 9
    wx = cur - r.icons["WifiStrong"][0]
    r.icon("WifiStrong", wx, layout["icon_y"])
    cur = wx - 8
    if st["ble"] or st["show_ble"]:
        key = "BleConnected" if st["ble"] == 2 else ("BleAdvertising" if st["ble"] == 1 else "BleOff")
        bx2 = cur - r.icons[key][0]
        r.icon(key, bx2, layout["icon_y"])
        cur = bx2 - 6
    if st["cli"]:
        cx2 = cur - r.icons["CliConnected"][0]
        r.icon("CliConnected", cx2, layout["icon_y"])
        cur = cx2 - 7
    if st.get("net_alert"):
        tw = r.measure(st["net_alert"], label)
        pill_w, pill_h = tw + 10, label.line_h + 2
        px = cur - pill_w
        py = (h - pill_h) // 2
        left_end = left_x + (r.measure(st["left_label"], label) if st["left_label"] else 0)
        if px >= left_end + 8:
            r.round_rect(px, py, pill_w, pill_h, 3, True, True)
            r.text(px + 5, py + 1, st["net_alert"], label, False)


def status_layouts():
    """Coordinate tables for the status bar: shipped values vs. Noto values."""
    return {
        "old": {"height": 28, "dot_cy": 13, "label_y": 7, "icon_y": 6, "pct_y": 7,
                "pill_h": 16, "pill_y": 6, "pill_pad": 1},
        # zh16 line box is 21px; ink sits y+1..y+17. Bar is 28px, so y=4 puts
        # ink at 5..21 — visually centred against the 15px icons at 6..20.
        # Alert pill height follows the font (line_h + 2) and is centred in the bar.
        "new": {"height": 28, "dot_cy": 13, "label_y": 4, "icon_y": 6, "pct_y": 7},
    }


def minus_one(r, metrics, layout):
    """Port of Note4MinusOnePage::RenderMonitorMode + DrawMetricBar."""
    y0 = 28
    L, R = 16, 384
    r.text(16, y0 + layout["hdr_y"], "系统状态监控", r.f["title"])
    r.text_right(384, y0 + layout["sub_y"], "实时终端空闲 · 5s 刷新", r.f["body"])
    r.hline(16, y0 + layout["hdr_rule"], 368)
    bars = [("CPU 占用", "ESP32-S3 双核", metrics["cpu"]),
            ("内存占用", f"{metrics['ram_used']} / {metrics['ram_total']} KB", metrics["ram"]),
            ("磁盘占用", f"{metrics['disk_used'] / 1024:.1f} / {metrics['disk_total'] / 1024:.1f} MB", metrics["disk"]),
            ("电池情况", metrics["bat_detail"], metrics["bat"])]
    for i, (title, detail, pct) in enumerate(bars):
        y = y0 + layout["first"] + i * layout["step"]
        r.text(L, y, title, r.f["title"])
        ps = f"{min(pct, 100)}%"
        pw = r.measure(ps, r.fonts["num15"])
        r.text_right(R, y + layout["pct_dy"], ps, r.fonts["num15"])
        if detail:
            r.text_right(R - pw - 10, y + layout["detail_dy"], detail, r.f["body"])
        by = y + layout["bar_dy"]
        # Firmware: RoundRect() draws only the 1px track outline, then the fill.
        r.round_rect(L, by, R - L, 14, 3, True, False)
        iw = R - L - 4
        fw = (min(pct, 100) * iw + 50) // 100
        if pct > 0 and fw < 3:
            fw = 3
        if fw > 0:
            r.round_rect(L + 2, by + 2, fw, 10, 2, True, True)
        # Firmware samples the track mid-line: if that pixel is white, draw the tick.
        for q in range(1, 4):
            tx = L + 2 + (iw * q) // 4
            if r.px[tx, by + 2 + 5] != 0:
                r.vline(tx, by + 10, 3)
    r.hline(0, 274, W)
    r.text_center(W // 2, 274 + layout["foot_dy"], "等待 CLI 文本流输入   长按下键: 返回桌面 1", r.f["body"])


def minus_one_layouts():
    return {
        "old": {"hdr_y": 8, "sub_y": 10, "hdr_rule": 29, "first": 39, "step": 47,
                "pct_dy": 1, "detail_dy": 2, "bar_dy": 21, "foot_dy": 6},
        # Ink centres: zh18 title y+2..19 (c=y+10.5), zh16 detail y+2..17 (c=y+9.5),
        # num15 y+2..12 (c=y+7) -> detail_dy=1, pct_dy=3 all land on y+10/10.5.
        "new": {"hdr_y": 6, "sub_y": 7, "hdr_rule": 31, "first": 42, "step": 50,
                "pct_dy": 3, "detail_dy": 1, "bar_dy": 27, "foot_dy": 4},
    }


def menu(r, breadcrumb, rows, selected, footer, layout):
    """Port of Note4SettingsUi::DrawMenuScreen."""
    st = {"page_count": 0, "page": 0, "left_label": breadcrumb, "ble": 1, "cli": True,
          "pct": 97, "show_ble": True}
    r.fill_rect(0, 0, W, H, False)
    status_bar(r, st, layout["status"])
    top, rh, gap = layout["list_top"], layout["row_h"], layout["row_gap"]
    nvis = 6
    start = 0
    if len(rows) > nvis and selected >= nvis:
        start = selected - nvis + 1
    vis = min(len(rows) - start, nvis)
    has_scroll = len(rows) > nvis
    bx, bw = 14, (364 if has_scroll else 372)
    for i in range(vis):
        idx = start + i
        active = idx == selected
        y = top + i * (rh + gap)
        r.round_rect(bx, y, bw, rh, 4, True, active)
        ink = not active
        r.text(bx + 12, y + layout["label_dy"], rows[idx][0], r.f["title"], ink)
        if rows[idx][1]:
            r.text_right(bx + bw - 12, y + layout["value_dy"], rows[idx][1], r.f["value"], ink)
    if has_scroll:
        track_h = nvis * rh + (nvis - 1) * gap
        r.vline(386, top, track_h)
        thumb_h = max(24, track_h * nvis // len(rows))
        max_start = len(rows) - nvis
        ty = top + (track_h - thumb_h) * start // max(1, max_start)
        r.round_rect(384, ty, 5, thumb_h, 2, True, True)
    r.hline(0, 274, W)
    r.text_center(W // 2, 274 + layout["foot_dy"], footer, r.f["body"])


def about(r, layout):
    """Port of Note4SettingsUi::RunAboutScreen."""
    st = {"page_count": 0, "page": 0, "left_label": "设置 › 关于", "ble": 1, "cli": True,
          "pct": 97, "show_ble": True}
    r.fill_rect(0, 0, W, H, False)
    status_bar(r, st, layout["status"])
    r.text(16, layout["title_y"], "Zectrix NOTE4 Dashboard", r.f["title"])
    r.text_right(384, layout["title_y"], "v1.2.0-obf", r.f["title"])
    r.hline(16, layout["title_rule"], 368)
    rows = [("固件版本", "v1.2.0-obf"), ("编译时间", "Dec 26 2026 14:32:05"),
            ("ESP-IDF", "v5.5.6"), ("硬件平台", "ESP32-S3 (16MB Flash / 8MB PSRAM)"),
            ("Wi-Fi MAC", "9C:13:9E:B6:91:20"), ("电池 / RTC", "97% (4085mV) · RTC 正常"),
            ("当前城市", "广州越秀")]
    for i, (k, v) in enumerate(rows):
        y = layout["first"] + i * layout["step"]
        r.text(18, y, k, r.f["value"])
        r.text_right(382, y, v, r.f["value"])
        if i + 1 < len(rows):
            r.dashed_hline(18, y + layout["rule_dy"], 364, 2, 3)
    r.hline(0, 274, W)
    r.text_center(W // 2, 274 + layout["foot_dy"], "长按上键: 返回设置", r.f["body"])


def settings_layouts():
    s_old = status_layouts()["old"]
    s_new = status_layouts()["new"]
    return {
        "old": {"status": s_old, "list_top": 36, "row_h": 34, "row_gap": 5, "label_dy": 9,
                "value_dy": 10, "foot_dy": 6, "title_y": 38, "title_rule": 58, "first": 68,
                "step": 28, "rule_dy": 20},
        # Row box 34px: zh18 ink y+2..20 in a 23px box -> dy 6 centres it (6+2..6+20
        # = 8..26 in a 0..33 box); zh16 ink y+2..17 in 21px -> dy 7 (9..24).
        # About rows: step 27, zh16 ink y+2..17, next ink starts y+29 -> rule at y+23.
        # Footer band 274..300 (c=287): zh16 ink y+2..17 -> foot_dy 4 (280..295).
        "new": {"status": s_new, "list_top": 36, "row_h": 34, "row_gap": 5, "label_dy": 6,
                "value_dy": 7, "foot_dy": 4, "title_y": 38, "title_y2": 38, "title_rule": 64,
                "first": 72, "step": 27, "rule_dy": 23},
    }


def contact_sheet(tiles, out, scale):
    cols = 2
    rows = (len(tiles) + cols - 1) // cols
    sheet = Image.new("L", (cols * (W * scale + 8) + 8, rows * (H * scale + 28) + 8), 180)
    d = ImageDraw.Draw(sheet)
    for i, (name, im) in enumerate(tiles):
        x = 8 + (i % cols) * (W * scale + 8)
        y = 8 + (i // cols) * (H * scale + 28)
        sheet.paste(im, (x, y + 20))
        d.text((x, y + 2), name, fill=0)
    sheet.save(out / "sheet.png")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out-dir", required=True)
    ap.add_argument("--scale", type=int, default=2)
    ap.add_argument("--roles", choices=["old", "new"], default="new")
    ap.add_argument("--only", default="")
    args = ap.parse_args()

    fonts = load_fonts(ROOT)
    icons = load_status_icons()
    roles = OLD if args.roles == "old" else NEW
    out = Path(args.out_dir)
    out.mkdir(parents=True, exist_ok=True)
    only = set(filter(None, args.only.split(",")))

    def new_r():
        return NativeRenderer(fonts, icons, roles)

    tiles = []
    st_full = {"page_count": 2, "page": 1, "left_label": "Agent 看板", "ble": 1, "cli": True,
               "pct": 97, "show_ble": True}
    frames = []

    def add(name, fn):
        frames.append((name, fn))

    sb = status_layouts()[args.roles]
    sl = settings_layouts()[args.roles]
    ml = minus_one_layouts()[args.roles]

    def frame_status(label, st, alert=None):
        def fn(r):
            r.fill_rect(0, 0, W, H, False)
            s = dict(st, net_alert=alert)
            status_bar(r, s, sb)
            # outline the bar so its height is visible in the preview
            r.hline(0, sb["height"], W, False)
        return fn

    add("status_normal", frame_status("status_normal", st_full))
    add("status_alert", frame_status("status_alert", st_full, alert="网络异常"))
    add("status_long", frame_status("status_long", dict(st_full, left_label="设置 › 页面显示")))

    def frame_minus(r):
        r.fill_rect(0, 0, W, H, False)
        status_bar(r, dict(st_full, page_count=0), sb)
        minus_one(r, {"cpu": 23, "ram": 61, "disk": 37, "bat": 97,
                      "ram_used": 243, "ram_total": 399, "disk_used": 1234.0, "disk_total": 3300.0,
                      "bat_detail": "4085mV · 充电中"}, ml)
    add("minus_one", frame_minus)

    def frame_menu(name, bc, rows, sel, foot):
        def fn(r):
            menu(r, bc, rows, sel, foot, sl)
        return fn

    add("settings_root", frame_menu("settings_root", "设置", [
        ("声音提醒", "音量 · 准时播报 ›"), ("页面显示", "粗体 · 主页 · 农历 ›"),
        ("时间天气", "24小时制 ›"), ("网络同步", "配网 · 同步周期 ›"),
        ("系统维护", "LED · 日志 · 重启 ›"), ("关于", "固件与硬件信息 ›")], 0,
        "上/下: 选择   OK: 进入   长按上键: 退出设置"))
    add("settings_network", frame_menu("settings_network", "设置 › 网络同步", [
        ("重新配网", "CW-2.4G"), ("待机联网", "开启"), ("Wi-Fi 模式", "按需省电"),
        ("同步周期", "15 分钟"), ("立即同步", "联网更新全部数据 ›")], 4,
        "上/下: 选择   OK: 确认/修改   长按上键: 返回"))
    add("settings_visible", frame_menu("settings_visible", "设置 › 可见页面", [
        ("天气看板", "✓ 显示"), ("Agent 看板", "✓ 显示")], 1,
        "上/下: 选择   OK: 切换显示   长按上键: 返回"))

    def frame_about(r):
        about(r, sl)
    add("settings_about", frame_about)

    for name, fn in frames:
        if only and name not in only:
            continue
        r = new_r()
        fn(r)
        im = r.img.convert("L").resize((W * args.scale, H * args.scale), Image.NEAREST)
        im.save(out / f"{name}.png")
        tiles.append((name, im))
        print(f"[{name}]")

    if len(tiles) > 1:
        contact_sheet(tiles, out, args.scale)
    print(f"saved {len(tiles)} frames to {out}")


if __name__ == "__main__":
    main()
