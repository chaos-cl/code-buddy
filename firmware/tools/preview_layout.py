"""Offline renderer for a desktop plugin layout.json, mirroring Note4DesktopPlugin.

Draws the layout with the real generated bitmap fonts and icon PNGs so a layout
can be checked for overlap, truncation and spacing before flashing. Not a
pixel-exact copy of the firmware (no partial refresh / ghosting), but text
metrics, pill boxes and truncation follow the same rules as
note4_plugin_runtime.cc.

Usage:
    python preview_layout.py plugins/desktop2_agent --out-dir <dir> [--scale 2]
"""
import argparse
import json
import re
from pathlib import Path

from PIL import Image, ImageDraw

W, H = 400, 300
FONT_FILES = {
    "zh12": "note4_font_zh12.h",
    "zh14": "note4_font_zh14.h",
    "zh16": "note4_font_zh16.h",
    "zh18": "note4_font_zh18.h",
    "num15": "note4_font_num15.h",
    "clock62": "note4_font_clock62.h",
    "temp42": "note4_font_temp42.h",
}
ENTRY_RE = re.compile(r"\{0x([0-9A-Fa-f]+), (\d+)U, (\d+), (\d+), (-?\d+), (-?\d+), (\d+)\}")
BYTES_RE = re.compile(r"0x([0-9A-Fa-f]{2})")
FONT_DIR = Path(__file__).resolve().parent.parent / "components" / "note4_ui" / "font"
# Packed 1bpp arrays in weather_icons.h (MSB-first, row stride = (w + 7) // 8).
WEATHER_ICONS_H = FONT_DIR.parent / "include" / "weather_icons.h"


def load_weather_icons():
    """Parse kIcons48 / kIcons24 / 12px micro icons into {(name, index): (w, h, bytes)}."""
    src = WEATHER_ICONS_H.read_text(encoding="utf-8")
    out = {}

    def grab(sym, count=None):
        m = re.search(rf"{sym}\s*(?:\[\d+\])?\s*(?:\[\d+\])?\s*=\s*\{{", src)
        if not m:
            return None
        body = src[m.end():]
        # Each icon's body is a brace-delimited block, possibly nested one level.
        depth, end = 1, 0
        for end, ch in enumerate(body):
            if ch == "{":
                depth += 1
            elif ch == "}":
                depth -= 1
                if depth == 0:
                    break
        return body[:end]

    def parse(blob, w, h):
        data = bytes(int(b, 16) for b in BYTES_RE.findall(blob))
        assert len(data) == ((w + 7) // 8) * h, f"weather icon {w}x{h}: {len(data)} bytes"
        return data

    for name, w, h in (("kIcons48", 48, 48), ("kIcons24", 24, 24)):
        blob = grab(name)
        if blob is None:
            continue
        # Split on the per-icon "{  // label" openers.
        parts = re.split(r"\{\s*//", blob)[1:]
        for i, part in enumerate(parts):
            out[(name, i)] = (w, h, parse("{" + part, w, h))
    for name in ("kLocationPin12", "kHumidityDrop12"):
        blob = grab(name)
        if blob is not None:
            out[(name, 0)] = (12, 12, parse(blob, 12, 12))
    return out


def draw_packed_1bpp(r, x, y, w, h, data, black=True):
    """Mirror Note4Canvas::DrawBitmap1bpp: bit (7 - col%8) is column col."""
    stride = (w + 7) // 8
    for row in range(h):
        base = row * stride
        for col in range(w):
            if data[base + (col >> 3)] & (0x80 >> (col & 7)):
                r.pixel(x + col, y + row, black)


class Font:
    def __init__(self, path):
        text = path.read_text(encoding="utf-8")
        self.line_h = int(re.search(r"kFont = \{\s*(\d+),", text).group(1))
        bmp_blob = bytes(int(b, 16) for b in BYTES_RE.findall(text.split("kEntries[", 1)[0]))
        self.glyphs = {}
        for cp, off, w, h, xo, yo, adv in ENTRY_RE.findall(text.split("kEntries[", 1)[1]):
            cp = int(cp, 16)
            self.glyphs[cp] = (bmp_blob[int(off):int(off) + ((int(w) + 7) // 8) * int(h)], int(w), int(h), int(xo), int(yo), int(adv))


def load_fonts(root):
    fonts = {}
    for name, fname in FONT_FILES.items():
        p = root / "firmware" / "components" / "note4_ui" / "font" / fname
        if p.exists():
            fonts[name] = Font(p)
    return fonts


def is_truthy(v):
    return v not in ("", "0", "false", "off", "no")


class Renderer:
    def __init__(self, fonts, assets, weather=None):
        self.fonts = fonts
        self.assets = assets
        self.weather = weather or {}
        self.img = Image.new("1", (W, H), 1)
        self.px = self.img.load()
        self.warnings = []

    def pixel(self, x, y, black):
        if 0 <= x < W and 0 <= y < H:
            self.px[x, y] = 0 if black else 1

    def glyph(self, font, cp):
        return font.glyphs.get(cp) or font.glyphs.get(ord("?"))

    def measure(self, text, font, spacing=0):
        w = 0
        for ch in text:
            g = self.glyph(font, ord(ch))
            w += (g[5] if g else font.line_h // 2) + spacing
        return w

    def text(self, x, y, s, font, black=True, spacing=0, bold=False):
        cx = x
        for ch in s:
            g = self.glyph(font, ord(ch))
            if g is None:
                cx += font.line_h // 2 + spacing
                continue
            data, w, h, xo, yo, adv = g
            rb = (w + 7) // 8
            for ry in range(h):
                row = data[ry * rb: ry * rb + rb]
                if not row:
                    break
                for rx in range(w):
                    if row[rx >> 3] & (0x80 >> (rx & 7)):
                        self.pixel(cx + xo + rx, y + yo + ry, black)
                        if bold:
                            self.pixel(cx + xo + rx + 1, y + yo + ry, black)
            cx += adv + spacing

    def text_right(self, rx, y, s, font, black=True, spacing=0):
        self.text(rx - self.measure(s, font, spacing), y, s, font, black, spacing)

    def text_center(self, cx, y, s, font, black=True, spacing=0):
        self.text(cx - self.measure(s, font, spacing) // 2, y, s, font, black, spacing)

    def hline(self, x, y, w, black=True):
        for i in range(w):
            self.pixel(x + i, y, black)

    def vline(self, x, y, h, black=True):
        for i in range(h):
            self.pixel(x, y + i, black)

    def dashed_hline(self, x, y, w, dash, gap, black=True):
        period = dash + max(0, gap)
        for i in range(w):
            if i % period < dash:
                self.pixel(x + i, y, black)

    def rect(self, x, y, w, h, black=True):
        self.hline(x, y, w, black)
        self.hline(x, y + h - 1, w, black)
        self.vline(x, y, h, black)
        self.vline(x + w - 1, y, h, black)

    def fill_rect(self, x, y, w, h, black=True):
        for yy in range(y, y + h):
            self.hline(x, yy, w, black)

    def _corner(self, cx, cy, dx, dy, r, black, filled):
        # firmware uses a fixed 3-step corner mask; approximate with quarter arc
        for i in range(r):
            for j in range(r):
                if (i + 0.5) ** 2 + (j + 0.5) ** 2 <= r * r:
                    self.pixel(cx + dx * i, cy + dy * j, black)
        if filled:
            pass

    def round_rect(self, x, y, w, h, r, black=True, filled=False):
        if w <= 0 or h <= 0:
            return
        r = max(0, min(r, w // 2, h // 2))
        if r == 0:
            (self.fill_rect if filled else self.rect)(x, y, w, h, black)
            return
        if filled:
            for yy in range(y, y + h):
                edge = 0
                dy = min(yy - y, y + h - 1 - yy)
                if dy < r:
                    # inset for a circular corner
                    edge = r - int((r * r - (r - dy - 0.5) ** 2) ** 0.5 + 0.5)
                self.hline(x + edge, yy, w - 2 * edge, black)
            return
        self.hline(x + r, y, w - 2 * r, black)
        self.hline(x + r, y + h - 1, w - 2 * r, black)
        self.vline(x, y + r, h - 2 * r, black)
        self.vline(x + w - 1, y + r, h - 2 * r, black)
        for cx, dx in ((x, 1), (x + w - 1, -1)):
            for cy, dy in ((y, 1), (y + h - 1, -1)):
                for i in range(r):
                    for j in range(r):
                        d2 = (r - i - 0.5) ** 2 + (r - j - 0.5) ** 2
                        if (r - 1) ** 2 <= d2 <= r * r:
                            self.pixel(cx + dx * i, cy + dy * j, black)

    def bitmap(self, x, y, im, black=True):
        if im.mode != "1":
            im = im.convert("L").point(lambda v: 0 if v < 128 else 255).convert("1")
        p = im.load()
        for yy in range(im.height):
            for xx in range(im.width):
                if p[xx, yy] == 0:
                    self.pixel(x + xx, y + yy, black)

    def truncate(self, s, font, max_w, spacing=0):
        if self.measure(s, font, spacing) <= max_w:
            return s
        ell_w = self.measure("...", font, spacing)
        budget = max(0, max_w - ell_w)
        out, width = "", 0
        for ch in s:
            g = self.glyph(font, ord(ch))
            adv = (g[5] if g else font.line_h // 2) + spacing
            if width + adv > budget:
                break
            out += ch
            width += adv
        return out + "..."


def expand(s, vars_):
    def rep(m):
        return vars_.get(m.group(1), "")
    return re.sub(r"\{\{([^}]+)\}\}", rep, s)


def wmo_to_icon(code):
    """Port of WmoToIcon() in note4_plugin_runtime.cc."""
    if code in (0, 1):
        return 0
    if code == 2:
        return 1
    if code == 3:
        return 2
    if code in (45, 48):
        return 6
    if code in (65, 66, 67, 82):
        return 4
    if 51 <= code <= 64 or code in (80, 81):
        return 3
    if 71 <= code <= 77 or code in (85, 86):
        return 7
    if code >= 95:
        return 5
    return 1


def wmo_to_short(code):
    """Port of WmoToShortLabelZh()."""
    if code in (0, 1):
        return "晴"
    if code == 2:
        return "多云"
    if code == 3:
        return "阴"
    if code in (45, 48):
        return "雾霾"
    if code in (65, 66, 67, 82):
        return "大雨"
    if 51 <= code <= 64 or code in (80, 81):
        return "小雨"
    if 71 <= code <= 77 or code in (85, 86):
        return "小雪"
    if code >= 95:
        return "雷雨"
    return "多云"


def aqi_level(aqi):
    """Port of AqiLevelZh()."""
    if aqi <= 50:
        return "优"
    if aqi <= 100:
        return "良"
    if aqi <= 150:
        return "轻度"
    if aqi <= 200:
        return "中度"
    return "重度"


def get(node, k, d):
    return node.get(k, d)


def exec_node(r, node, vars_, depth=0, ox=0, oy=0, tag=""):
    op = node.get("op", "")
    black = node.get("black", True)
    if op == "cond_if":
        var = node.get("var", "")
        val = vars_.get(var, "")
        cond = (val == node["eq"]) if "eq" in node else is_truthy(val)
        for c in (node.get("children", []) if cond else node.get("else_children", [])):
            exec_node(r, c, vars_, depth + 1, ox, oy, tag)
    elif op == "hline":
        r.hline(ox + node["x"], oy + node["y"], node["w"], black)
    elif op == "vline":
        r.vline(ox + node["x"], oy + node["y"], node["h"], black)
    elif op == "dashed_hline":
        r.dashed_hline(ox + node["x"], oy + node["y"], node["w"], node.get("dash", 2), node.get("gap", 2), black)
    elif op == "rect":
        r.rect(ox + node["x"], oy + node["y"], node["w"], node["h"], black)
    elif op == "fill_rect":
        r.fill_rect(ox + node["x"], oy + node["y"], node["w"], node["h"], black)
    elif op in ("round_rect", "fill_round_rect"):
        r.round_rect(ox + node["x"], oy + node["y"], node["w"], node["h"], node.get("r", 3), black, op == "fill_round_rect")
    elif op == "text":
        font = r.fonts[node.get("font", "zh12")]
        spacing = node.get("spacing", 0)
        max_w = node.get("max_w", 0)
        x, y = ox + node["x"], oy + node["y"]
        txt = expand(node.get("text", ""), vars_)
        if max_w > 0 and r.measure(txt, font, spacing) > max_w:
            fb = node.get("fallback_text", "")
            if fb:
                txt = expand(fb, vars_)
            fbf = node.get("fallback_font", "")
            if fbf and r.measure(txt, font, spacing) > max_w:
                old_h = font.line_h
                font = r.fonts[fbf]
                y += (old_h - font.line_h) // 2
                r.warnings.append(f"text '{txt[:24]}' fell back to {fbf} at {tag}")
            if node.get("truncate", False) and r.measure(txt, font, spacing) > max_w:
                txt = r.truncate(txt, font, max_w, spacing)
                r.warnings.append(f"text '{expand(node.get('text', ''), vars_)[:24]}' truncated at {tag}")
        align = node.get("align", "left")
        if align == "right":
            r.text_right(x, y, txt, font, black, spacing)
        elif align == "center":
            r.text_center(x, y, txt, font, black, spacing)
        else:
            r.text(x, y, txt, font, black, spacing)
        w = r.measure(txt, font, spacing)
        if align == "right":
            x -= w
        elif align == "center":
            x -= w // 2
        if x < 0 or x + w > W:
            r.warnings.append(f"text '{txt[:24]}' runs off-canvas horizontally at {tag}")
        if y + font.line_h > H:
            r.warnings.append(f"text '{txt[:24]}' runs off-canvas vertically at {tag}")
    elif op == "pill":
        font = r.fonts[node.get("font", "zh12")]
        txt = expand(node.get("text", ""), vars_)
        filled = node.get("filled", True)
        fv = node.get("filled_var", "")
        if fv:
            filled = is_truthy(vars_.get(fv, ""))
        icon_name = node.get("icon", "")
        iv = node.get("icon_var", "")
        if iv and vars_.get(iv):
            icon_name = node.get("icon_prefix", "") + vars_[iv]
        icon = r.assets.get(icon_name) if icon_name else None
        pad_x = 5 if icon else 4
        icon_w = icon.width if icon else 0
        icon_gap = 3 if (icon is not None and txt) else 0
        text_w = r.measure(txt, font)
        w = pad_x + icon_w + icon_gap + text_w + pad_x
        h = max(font.line_h + 2, (icon.height + 4) if icon else 0)
        y = oy + node["y"]
        x = ox + node["right_x"] - w if "right_x" in node else ox + node["x"]
        fg_black = not filled
        if filled:
            r.round_rect(x, y, w, h, 3, True, True)
        else:
            r.round_rect(x, y, w, h, 3, True, False)
        cx = x + pad_x
        if icon:
            r.bitmap(cx, y + (h - icon.height) // 2, icon, fg_black)
            cx += icon.width + icon_gap
        r.text(cx, y + (h - font.line_h) // 2, txt, font, fg_black)
        if x < 0 or x + w > W or y < 0 or y + h > H:
            r.warnings.append(f"pill '{txt[:16]}' off-canvas at {tag}")
        node["_box"] = (x, y, w, h)
    elif op == "icon":
        name = node.get("name", "")
        nv = node.get("name_var", "")
        if nv and vars_.get(nv):
            name = vars_[nv]
        im = r.assets.get(name)
        if im is not None:
            x, y = ox + node["x"], oy + node["y"]
            r.bitmap(x, y, im, black)
            node["_box"] = (x, y, im.width, im.height)
        else:
            r.warnings.append(f"icon '{name}' not found at {tag}")
    elif op == "weather_icon":
        # Note4DesktopPlugin::ExecuteDrawOp "weather_icon"
        wmo = int(vars_.get(node.get("wmo_var", "weather.wmo"), "2") or 2)
        icon = wmo_to_icon(wmo)
        sz = node.get("size", 48)
        key = ("kIcons24", icon) if sz == 24 else ("kIcons48", icon)
        w, h, data = r.weather[key]
        draw_packed_1bpp(r, ox + node["x"], oy + node["y"], w, h, data, black)
    elif op == "temp_hero":
        tval = vars_.get(node.get("temp_var", "weather.temp"), "--")
        rx = ox + node.get("right_x", 388)
        y = oy + node.get("y", 43)
        unit = "°C"
        unit_w = r.measure(unit, r.fonts["num15"])
        r.text_right(rx, y + 5, unit, r.fonts["num15"], True)
        r.text_right(rx - unit_w - 1, y, tval, r.fonts["temp42"], True, -1)
    elif op == "aqi_badge":
        # Note4DesktopPlugin::ExecuteDrawOp "aqi_badge"; optional "font" (default zh12).
        rx = ox + node.get("right_x", 388)
        y = oy + node.get("y", 116)
        valid = is_truthy(vars_.get(node.get("valid_var", "weather.aqi_valid"), "1"))
        f = r.fonts[node.get("font", "zh12")]
        if not valid:
            r.text_right(rx, y, "AQI --", f, True)
            return
        aqi = vars_.get(node.get("aqi_var", "weather.aqi"), "--")
        lvl = vars_.get(node.get("level_var", "weather.aqi_level"), "优")
        tag_w = r.measure(lvl, f)
        badge_w = tag_w + 8
        badge_x = rx - badge_w
        r.round_rect(badge_x, y - 1, badge_w, f.line_h + 2, 3, True, True)
        r.text(badge_x + 4, y, lvl, f, False)
        r.text_right(badge_x - 4, y, "AQI " + aqi, f, True)
    elif op == "weather_pair":
        cx = ox + node.get("cx", 66)
        y = oy + node.get("y", 173)
        wmo = int(vars_.get(node.get("wmo_var", "forecast.0.wmo"), "0") or 0)
        lbl = vars_.get(node.get("label_var", "forecast.0.short")) or wmo_to_short(wmo)
        f = r.fonts[node.get("font", "zh12")]
        lbl_w = r.measure(lbl, f)
        pair_w = 24 + 5 + lbl_w
        px = cx - pair_w // 2
        w, h, data = r.weather[("kIcons24", wmo_to_icon(wmo))]
        draw_packed_1bpp(r, px, y, w, h, data, True)
        # Label line box is vertically centred on the 24px icon (y + (24 - line_h) / 2);
        # clamped at 0 so zh12 keeps its original y+5 baseline.
        r.text(px + 24 + 5, y + max(0, (24 - f.line_h) // 2), lbl, f, True)


def render(layout, fonts, assets, vars_, weather=None):
    r = Renderer(fonts, assets, weather)
    for n in layout:
        exec_node(r, n, vars_, tag=vars_.get("_tag", ""))
    return r


# Variable sets covering every branch of the desktop2_agent layout.
def desktop2_variants():
    def item(i, agent, title, detail, status, label, elapsed, urgent="0", filled="0"):
        p = f"item.{i}."
        return {
            p + "present": "1", p + "agent": agent, p + "title": title, p + "detail": detail,
            p + "status": status, p + "status_label": label, p + "elapsed": elapsed,
            p + "urgent": urgent, p + "filled": filled,
        }

    base = {
        "hub.online": "0", "items.has_any": "0", "page.multi": "0", "time.hhmm": "14:32",
        "agent.summary_pill": "未连接 HUB", "agent.summary_meta": "需运行 CLI 启动聚合服务",
        "agent.summary_urgent": "0", "agent.footer_left": "支持: Codex/AGY/ZCode/Claude/DSH/OBF",
        "agent.footer_right": "离线待命", "page.label": "1/1",
    }
    long_title = "重构插件运行时的字体解析并补充单元测试用例覆盖边界情况"
    long_detail = "正在执行: 修改 note4_plugin_runtime.cc 之后运行 idf.py build 确认没有新增警告"
    # Copy mirrors cli/src/commands/agent.rs build_device_payload() so the preview
    # exercises the real worst-case strings, not invented ones.
    cases = []
    cases.append(("offline", dict(base)))
    online = dict(base, **{"hub.online": "1", "agent.summary_pill": "! 需处理 2",
                           "agent.summary_meta": "执行中 2 · 共 6 任务",
                           "agent.footer_left": "Codex 2  AGY 1  ZCode 1  Claude 1  Dsh 1  OBF 1",
                           "agent.footer_right": "请回桌面处理 2 项"})
    cases.append(("online_empty", dict(base, **{
        "hub.online": "1", "agent.summary_pill": "空闲监听中", "agent.summary_meta": "等待 Agent 任务事件",
        "agent.footer_left": "Hooks 就绪 · 按需推送", "agent.footer_right": "全部就绪"})))
    cases.append(("one", dict(online, **{
        "items.has_any": "1",
        **item(0, "codex", "修复登录页面样式", "正在执行: 修改 styles.css", "running", "执行中", "2m14s", "1", "1")})))
    full = dict(online, **{"items.has_any": "1", "page.multi": "1", "page.label": "1/2"})
    for i in range(4):
        full.update(item(i, ["codex", "claude", "obf", "zcode"][i], long_title, long_detail,
                         ["running", "approval", "error", "done"][i],
                         ["执行中", "待审批", "异常中断", "已完成"][i],
                         ["123m45s", "3m41s", "0m07s", "58m02s"][i],
                         ["1", "1", "0", "0"][i], ["1", "1", "0", "0"][i]))
    cases.append(("full_paged", full))
    return cases


# Variable sets for the stock weather desktop. Values mirror what
# Note4DesktopPlugin::BuildLiveVarsLocked() and ApplyWeatherSnapshotLocked() emit.
def desktop1_weather_variants():
    def fc(i, label, date, wmo, lo, hi):
        p = f"forecast.{i}."
        return {p + "label": label, p + "date": date, p + "wmo": str(wmo),
                p + "short": wmo_to_short(wmo), p + "min": str(lo), p + "max": str(hi)}

    def w(temp, hum, wmo, aqi, valid="1"):
        return {"weather.temp": str(temp), "weather.humidity": str(hum), "weather.wmo": str(wmo),
                "weather.aqi": str(aqi), "weather.aqi_level": aqi_level(aqi),
                "weather.aqi_valid": valid}

    base = {"time.hhmm": "14:32", "time.is_12h": "0", "time.ampm": "下午", "time.year": "2026",
            "time.month": "12", "time.day": "26", "time.weekday": "周六", "time.lunar": "农历冬月初八",
            "time.lunar_short": "冬月初八", "config.location": "广州越秀", "config.show_lunar": "1",
            "quote.formatted": "「行到水穷处，坐看云起时。」 — 王维"}
    normal = dict(base, **w(24, 62, 2, 38), **fc(0, "明天", "12/27", 0, 17, 25),
                  **fc(1, "周一", "12/28", 61, 15, 21), **fc(2, "周二", "12/29", 2, 16, 23))
    cases = [("weather_normal", normal)]
    # Worst case: longest lunar string, longest labels, 3-char AQI level, 3-digit AQI.
    cases.append(("weather_worst", dict(normal, **{
        "time.is_12h": "1", "time.hhmm": "03:08", "time.lunar": "农历闰十一月廿九",
        "config.location": "乌鲁木齐市", "quote.formatted": "「路漫漫其修远兮，吾将上下而求索。」 — 屈原",
        **w(-3, 98, 95, 285), **fc(0, "后天", "12/27", 65, -5, 2), **fc(1, "周一", "12/28", 3, -8, -1),
        **fc(2, "周二", "12/29", 71, -12, -4)})))
    cases.append(("weather_12h_noaqi", dict(normal, **{
        "time.is_12h": "1", "time.hhmm": "11:45", "config.show_lunar": "0",
        "quote.formatted": "「海内存知己，天涯若比邻。」 — 王勃", **w(31, 40, 0, 0, "0"),
        **fc(0, "明天", "12/27", 1, 24, 31), **fc(1, "周一", "12/28", 2, 22, 28),
        **fc(2, "周二", "12/29", 45, 21, 26)})))
    return cases


def load_layout(pdir):
    """Read the layout from layout.json, or the manifest's inline "layout" array."""
    lj = pdir / "layout.json"
    if lj.exists():
        return json.loads(lj.read_text(encoding="utf-8"))
    man = json.loads((pdir / "manifest.json").read_text(encoding="utf-8"))
    return man["layout"]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("plugin_dir")
    ap.add_argument("--out-dir", required=True)
    ap.add_argument("--scale", type=int, default=2)
    args = ap.parse_args()

    root = Path(__file__).resolve().parent.parent.parent
    fonts = load_fonts(root)
    pdir = Path(args.plugin_dir)
    layout = load_layout(pdir)
    assets = {}
    for p in (pdir / "assets").glob("*.png"):
        assets[p.stem] = Image.open(p).convert("L")
    weather = load_weather_icons()
    # pin12 / drop12 are built into the firmware, not bundled assets.
    for key, nm in (("pin12", ("kLocationPin12", 0)), ("drop12", ("kHumidityDrop12", 0))):
        w, h, data = weather[nm]
        im = Image.new("1", (w, h), 1)
        pix = im.load()
        stride = (w + 7) // 8
        for row in range(h):
            for col in range(w):
                if data[row * stride + (col >> 3)] & (0x80 >> (col & 7)):
                    pix[col, row] = 0
        assets[key] = im

    out = Path(args.out_dir)
    out.mkdir(parents=True, exist_ok=True)
    if pdir.name == "desktop2_agent":
        cases = desktop2_variants()
    elif pdir.name == "desktop1_weather":
        cases = desktop1_weather_variants()
    else:
        cases = [("default", {})]
    tiles = []
    for name, vars_ in cases:
        vars_ = dict(vars_, _tag=name)
        r = render(layout, fonts, assets, vars_, weather)
        im = r.img.convert("L").resize((W * args.scale, H * args.scale), Image.NEAREST)
        im.save(out / f"{name}.png")
        tiles.append((name, im))
        print(f"[{name}]")
        for w in r.warnings:
            print(f"  ! {w}")

    # contact sheet
    cols = 2
    rows = (len(tiles) + cols - 1) // cols
    sheet = Image.new("L", (cols * (W * args.scale + 8) + 8, rows * (H * args.scale + 28) + 8), 180)
    d = ImageDraw.Draw(sheet)
    for i, (name, im) in enumerate(tiles):
        x = 8 + (i % cols) * (W * args.scale + 8)
        y = 8 + (i // cols) * (H * args.scale + 28)
        sheet.paste(im, (x, y + 20))
        d.text((x, y + 2), name, fill=0)
    sheet.save(out / "sheet.png")
    print(f"saved {len(tiles)} frames + sheet.png to {out}")


if __name__ == "__main__":
    main()
