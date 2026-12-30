# 生成难度表图片：读取 tiers JSON + 选项，从 SQLite 取封面，拼到固定尺寸背景上。
# 用法：python generate_table.py --input <tiers.json> --output <out.png>

import argparse
import base64
import io
import json
import os
import re
import sqlite3

from PIL import Image, ImageDraw, ImageFont

ROOT = os.path.dirname(os.path.abspath(__file__))
DB_PATH = os.environ.get("MAIMAI_DB") or os.path.join(ROOT, "data", "songs.db")


def _resolve_bg_path() -> str:
    """背景图：环境变量 TABLE_BG → 项目内 assets/bg1.png → 旧位置 ../../servPlan/bg1.png。"""
    candidates = [
        os.environ.get("TABLE_BG", "").strip(),
        os.path.join(ROOT, "assets", "bg1.png"),
        os.path.join(ROOT, "..", "..", "servPlan", "bg1.png"),
    ]
    for p in candidates:
        if p and os.path.exists(p):
            return p
    return candidates[-1]


BG_PATH = _resolve_bg_path()

# ---- 固定画布（bg1 尺寸）----
CANVAS_W = 2560
CANVAS_H = 2880

# ---- 布局 ----
MARGIN_X = 96
MARGIN_TOP = 72
MARGIN_BOTTOM = 56
INNER_X = 40
TITLE_H = 170       # 标题区高度（有标题时）
DESC_H = 220        # 说明区高度（有说明时）
LABEL_COL_W = 170   # 左侧等级标签列宽（标签与封面保持约 50px 间距）
TABLE_LEFT = 120    # 难度表左边缘（更贴近左侧面板边界）
TABLE_RIGHT = 2290  # 难度表右边缘（右侧留出更多空白）
TEXT_COLOR = (222, 52, 152)   # 标题/标签/数字的文字颜色（更亮，接近参考图的品红）
LV_ALT_COLOR = (33, 203, 103)  # 定数里 "/" 及其后部分的补色（TEXT_COLOR 的 RGB 补色 255-c）
DESC_COLOR = (0, 0, 0)        # 说明文字默认黑色
REMASTER_BORDER = (220, 188, 247)  # #dcbcf7
BADGE_SD_BG = (47, 123, 255)       # #2f7bff —— 前端 .card-badge.sd
BADGE_DX_BG = (255, 140, 47)       # #ff8c2f —— 前端 .card-badge.dx
BADGE_TEXT = (255, 255, 255)

# 说明文字：每行是若干 (文本, 是否用标题色) 片段；默认黑色
DESC_P1 = [
    [("本表是参考排行榜数据、分析谱面特点得出", False)],
    [("在充分研究且游玩谱面的前提下", True)],
    [("主要针对达成", False), ("100.5左右", True), (" 成绩的相对难度", False)],
    [("当然对于想达成其他水准成绩的玩家，此表仍有参考价值", False)],
]
DESC_P2_HEAD = [[("个人差因素说明", False)]]
DESC_P2 = [
    [("例如表上标为3档的歌，体感为2或4档 ", False), ("均为正常现象", True)],
    [("体感超出正常范围可视作个人的擅长/不擅长曲目", False)],
]


def is_standard_label(label: str) -> bool:
    """标准难度：15、14.9、14+ 这类。"""
    return bool(re.fullmatch(r"\d+(\.\d+)?\+?", (label or "").strip()))


def is_personal_label(label: str) -> bool:
    """个人差难度：1-2、1 - 2、13+ - 0 这类区间标签。"""
    return bool(re.fullmatch(r"\d+\+?\s*[-－—~～]\s*\d+\+?", (label or "").strip()))


def has_big_number(label: str) -> bool:
    """标签里出现大于 10 的数（如 13+ - 0），这类等级视为最简单的等级。"""
    return any(float(n) > 10 for n in re.findall(r"\d+(?:\.\d+)?", label or ""))


# ---- 字体 ----
# 查找顺序：环境变量 FONTS_DIR → 项目内 assets/fonts/ → Windows 字体目录
#           → Linux/macOS 常见字体目录（Noto CJK、文泉驿、思源黑体 …）。
# 华康勘亭流 W9 / 华康 POP2 体 W9 需自行确认授权后放进 assets/fonts；
# 没有时自动回退到系统字体，程序仍可正常运行。

CJK_FONT_FILES = [
    "华康勘亭流W9(P).TTF",
    "msyh.ttc",
    "msyhbd.ttc",
    "simhei.ttf",
    "meiryo.ttc",
    # Linux / macOS 常见回退
    "NotoSansCJK-Regular.ttc",
    "NotoSansCJKsc-Regular.otf",
    "NotoSansSC-Regular.otf",
    "SourceHanSansCN-Regular.otf",
    "wqy-microhei.ttc",
    "wqy-zenhei.ttc",
    "DejaVuSans.ttf",
]
CJK_BOLD_FONT_FILES = [
    "华康勘亭流W9(P).TTF",
    "msyhbd.ttc",
    "simhei.ttf",
] + CJK_FONT_FILES
NUM_FONT_FILES = [
    "华康POP2体W9-GB.ttc",
    "arialbd.ttf",
    "arial.ttf",
    "segoeuib.ttf",
    # Linux / macOS 常见回退
    "DejaVuSans-Bold.ttf",
    "LiberationSans-Bold.ttf",
    "NotoSans-Bold.ttf",
    "NotoSansCJK-Bold.ttc",
]
BADGE_FONT_FILES = [
    "msyhbd.ttc",
    "msyh.ttc",
    "simhei.ttf",
    "arialbd.ttf",
    "DejaVuSans-Bold.ttf",
    "NotoSansCJK-Bold.ttc",
    "NotoSans-Bold.ttf",
]

_FONT_INDEX = None


def _font_dirs():
    dirs = []
    env = os.environ.get("FONTS_DIR", "").strip()
    if env:
        dirs.append(env)
    dirs.append(os.path.join(ROOT, "assets", "fonts"))
    local = os.environ.get("LOCALAPPDATA", "").strip()
    if local:
        dirs.append(os.path.join(local, "Microsoft", "Windows", "Fonts"))
    dirs.append(os.path.join(os.environ.get("WINDIR", r"C:\Windows"), "Fonts"))
    dirs += [
        "/usr/share/fonts",
        "/usr/local/share/fonts",
        os.path.expanduser("~/.local/share/fonts"),
        os.path.expanduser("~/.fonts"),
    ]
    return [d for d in dirs if d and os.path.isdir(d)]


def _font_index():
    """扫描字体目录，建立 小写文件名 → 绝对路径 的索引（只扫一次）。"""
    global _FONT_INDEX
    if _FONT_INDEX is not None:
        return _FONT_INDEX
    index = {}
    for d in _font_dirs():
        try:
            for base, _dirs, files in os.walk(d):
                for f in files:
                    if f.lower().endswith((".ttf", ".ttc", ".otf")):
                        index.setdefault(f.lower(), os.path.join(base, f))
        except OSError:
            continue
    _FONT_INDEX = index
    return index


def _load_font(names, size):
    index = _font_index()
    for name in names:
        path = index.get(name.lower())
        if not path:
            continue
        try:
            return ImageFont.truetype(path, size)
        except Exception:
            continue
    return None


def find_font(size: int, cjk: bool = False, bold: bool = False):
    names = (CJK_BOLD_FONT_FILES if bold else CJK_FONT_FILES) if cjk else NUM_FONT_FILES
    font = _load_font(names, size)
    return font if font is not None else ImageFont.load_default()


def draw_line_segments(draw, cx, cy, segments, font):
    """在 (cx, cy) 水平居中绘制一行混色文字。segments: [(text, 是否标题色)]"""
    widths = [font.getlength(t) for t, _ in segments]
    x = cx - sum(widths) / 2
    for (text, highlight), w in zip(segments, widths):
        draw.text(
            (x, cy),
            text,
            font=font,
            anchor="lm",
            fill=TEXT_COLOR if highlight else DESC_COLOR,
        )
        x += w


def draw_type_badge(draw, x, y, S, typ):
    """在封面右上角画 SD/DX 小标签（对应前端标准卡片的 .card-badge）。"""
    is_sd = typ == "Standard"
    text = "SD" if is_sd else "DX"
    bg = BADGE_SD_BG if is_sd else BADGE_DX_BG
    fs = max(10, int(round(S * 0.14)))
    font = _load_font(BADGE_FONT_FILES, fs) or find_font(fs, cjk=True, bold=True)
    tw = font.getlength(text)
    pad_x = max(3, int(round(S * 0.07)))
    pad_y = max(1, int(round(S * 0.02)))
    bw = int(round(tw)) + 2 * pad_x
    bh = int(round(fs * 1.4)) + 2 * pad_y
    off = max(2, int(round(S * 0.04)))
    x0 = x + S - off - bw
    y0 = y + off
    r = max(2, int(round(S * 0.055)))
    draw.rounded_rectangle([x0, y0, x0 + bw, y0 + bh], radius=r, fill=bg)
    draw.text((x0 + bw / 2, y0 + bh / 2), text, font=font, anchor="mm", fill=BADGE_TEXT)


def draw_lv_text(draw, cx, cy, text, font, color=TEXT_COLOR, alt_color=LV_ALT_COLOR):
    """水平居中绘制定数；若含 "/"（如 14.5/14.7），"/" 及其后面的部分用补色。"""
    text = str(text)
    if "/" in text:
        idx = text.index("/")
        head, tail = text[:idx], text[idx:]
    else:
        head, tail = text, ""
    w_head = font.getlength(head)
    w_tail = font.getlength(tail)
    x = cx - (w_head + w_tail) / 2
    if head:
        draw.text((x, cy), head, font=font, anchor="lm", fill=color)
    if tail:
        draw.text((x + w_head, cy), tail, font=font, anchor="lm", fill=alt_color)


def resolve(tiers):
    """返回 [{label, covers:[{data, lv, dif}], kind, labelImage}]，
    kind 为 standard / personal / special。"""
    conn = sqlite3.connect(DB_PATH)
    out = []
    for tier in tiers:
        label = (tier.get("label") or "").strip()
        label_image = (tier.get("labelImage") or "").strip()
        if label_image:
            kind = "special"
        elif is_standard_label(label):
            kind = "standard"
        elif is_personal_label(label):
            kind = "personal"
        else:
            continue
        covers = []
        lv_overrides = tier.get("lvOverrides") or {}
        for sid in tier.get("images", []):
            row = conn.execute("SELECT shortId, lv, dif, type FROM songs WHERE id = ?", (sid,)).fetchone()
            if not row:
                continue
            short_id, lv, dif, typ = row
            # 前端在详细卡片里改过定数：传入的 lv 若与库里的不同，以传入值为准
            ov = lv_overrides.get(sid) if isinstance(lv_overrides, dict) else None
            if isinstance(ov, str) and ov.strip() and ov.strip() != lv:
                lv = ov.strip()
            blob = conn.execute("SELECT data FROM covers WHERE shortId = ?", (short_id,)).fetchone()
            if not blob:
                continue
            covers.append({"data": blob[0], "lv": lv, "dif": dif, "type": typ})
        if covers or kind == "special":
            out.append({"label": label, "covers": covers, "kind": kind, "labelImage": label_image})
    conn.close()
    return out


def load_bg():
    if os.path.exists(BG_PATH):
        return Image.open(BG_PATH).convert("RGB")
    return Image.new("RGB", (CANVAS_W, CANVAS_H), (255, 183, 204))


def apply_overlay(bg):
    """加一层半透明纯色遮罩覆盖内容区，保证内容清晰。"""
    overlay = Image.new("RGBA", bg.size, (0, 0, 0, 0))
    d = ImageDraw.Draw(overlay)
    x0, y0 = MARGIN_X, MARGIN_TOP
    x1, y1 = CANVAS_W - MARGIN_X, CANVAS_H - MARGIN_BOTTOM
    d.rounded_rectangle([x0, y0, x1, y1], radius=28, fill=(255, 255, 255, 150))
    return Image.alpha_composite(bg.convert("RGBA"), overlay).convert("RGB")


def fit_layout(counts, W_mid, H_mid):
    """根据封面数求出尽量填满表格区域的封面尺寸与间距。"""
    n = len(counts)
    best = None
    for S in range(60, 241, 2):
        g = max(8, S // 10)
        lv_h = max(18, int(S * 0.32))
        cell_h = S + lv_h
        per_row = max(1, (W_mid + g) // (S + g))
        base_gap = max(12, S // 5)
        total_rows = sum((c + per_row - 1) // per_row for c in counts)
        h = total_rows * (cell_h + g) + (n - 1) * base_gap
        if h <= H_mid and (best is None or h > best[0]):
            best = (h, S, g, base_gap, per_row, cell_h, lv_h)
    if best is None:
        S = 56
        g = 8
        lv_h = max(18, int(S * 0.32))
        cell_h = S + lv_h
        per_row = max(1, (W_mid + g) // (S + g))
        return S, g, 10, per_row, cell_h, lv_h
    h, S, g, base_gap, per_row, cell_h, lv_h = best
    extra = H_mid - h
    tier_gap = base_gap + (min(extra // (n - 1), S) if n > 1 else 0)
    return S, g, tier_gap, per_row, cell_h, lv_h


def personal_layout(groups, x_left, x_right, y_top, S, flip_rows=False):
    """个人差难度的流式布局：每组 = 若干封面 + 标签，组间留出间距。
    每行水平居中；flip_rows=True 时把行序上下翻转（最低难度在左下，最高在右上）。
    返回 (height, rows, placements, info)。"""
    g = max(8, S // 10)
    lv_h = max(18, int(S * 0.32))
    cell_h = S + lv_h
    label_font = find_font(max(30, int(S * 0.52)))
    lv_font = find_font(max(14, int(S * 0.22)))
    label_gap = max(16, S // 3)
    group_gap = max(30, int(S * 0.62))

    placements = []  # (kind, x, y, payload, width)
    x = x_left
    y = y_top
    rows = 1
    line_w = x_right - x_left

    for grp in groups:
        covers = grp["covers"]
        n = len(covers)
        lw = int(label_font.getlength(grp["label"]))
        group_w = n * (S + g) - g + label_gap + lw

        # 整组换行（组宽能放进一行时），保证一组封面和它的标签在同一行
        if x > x_left and group_w <= line_w and x + group_w > x_right:
            x = x_left
            y += cell_h + g
            rows += 1

        for ci, cover in enumerate(covers):
            if ci > 0 and x + S > x_right:
                x = x_left
                y += cell_h + g
                rows += 1
            placements.append(("cover", x, y, cover, S))
            x += S + (g if ci < n - 1 else 0)

        x += label_gap
        if x > x_left and x + lw > x_right:
            x = x_left
            y += cell_h + g
            rows += 1
        placements.append(("label", x, y, grp["label"], lw))
        x += lw + group_gap

    # 每一行内容在水平方向居中
    center_x = (x_left + x_right) / 2
    row_bounds = {}
    for _kind, px, py, _payload, w in placements:
        lo, hi = row_bounds.get(py, (px, px + w))
        row_bounds[py] = (min(lo, px), max(hi, px + w))
    centered = []
    for kind, px, py, payload, w in placements:
        lo, hi = row_bounds[py]
        shift = int(round(center_x - (lo + hi) / 2))
        centered.append((kind, px + shift, py, payload, w))
    placements = centered

    # 行序上下翻转：让最低难度在左下、最高难度在右上
    stride = cell_h + g
    if flip_rows and rows > 1:
        placements = [
            (kind, px, y_top + (rows - 1) * stride - (py - y_top), payload, w)
            for kind, px, py, payload, w in placements
        ]

    height = rows * cell_h + (rows - 1) * g
    info = {"S": S, "g": g, "lv_h": lv_h, "label_font": label_font, "lv_font": lv_font}
    return height, rows, placements, info


def decode_label_image(data_url: str):
    """把 data:image/...;base64,... 解码成 PIL 图像（失败返回 None）。"""
    try:
        if not data_url or "," not in data_url:
            return None
        raw = base64.b64decode(data_url.split(",", 1)[1])
        im = Image.open(io.BytesIO(raw))
        im.load()
        return im.convert("RGBA")
    except Exception:
        return None


def _special_metrics(spc_tiers, S, avail_w, label_h=None):
    """按给定封面尺寸 S 和可用宽度 avail_w，算出特殊等级区块的尺寸与各组相对位置。
    特殊等级按流式排布：一组 = [图片标签][该等级的封面...]，放不下就换行。"""
    g = max(8, S // 10)
    lv_h = max(18, int(S * 0.32))
    cell_h = S + lv_h
    img_h = label_h if label_h else max(36, int(S * 0.55))
    gap_img = max(14, S // 4)
    group_gap = max(20, int(S * 0.4))

    x = 0
    y = 0
    block_w = 0
    items = []
    for t in spc_tiers:
        img = t.get("_img")
        iw = 0
        if img is not None and img.height > 0:
            iw = max(1, int(round(img_h * img.width / img.height)))
        iw = min(iw, max(0, avail_w - gap_img - S))
        n = len(t["covers"])
        cpr = max(1, (avail_w - iw - gap_img + g) // (S + g)) if n else 1
        occ_rows = max(1, (n + cpr - 1) // cpr) if n else 1
        cw = (min(n, cpr) * (S + g) - g) if n else 0
        # 图片放在封面右边：一组 = [封面...][图片]
        gw = (cw + gap_img + iw) if (n and iw > 0) else (cw if n else iw)
        gh = occ_rows * cell_h + (occ_rows - 1) * g

        if x > 0 and x + gw > avail_w:
            x = 0
            y += cell_h + group_gap

        items.append(
            {"img": img, "iw": iw, "cw": cw, "x": x, "y": y, "cpr": cpr, "covers": t["covers"], "w": gw, "h": gh}
        )
        block_w = max(block_w, x + gw)
        if occ_rows > 1:
            y += gh + group_gap
            x = 0
        else:
            x += gw + group_gap
    block_h = max((it["y"] + it["h"]) for it in items) if items else 0
    return block_w, block_h, items


def place_specials(spc_tiers, std_rows, area_x, S, g, cell_h, lv_h, table_top, table_right):
    """在标准难度区域的「右上空白」里找位置放特殊等级区块。
    返回 (x0, y0, Sp, gg, lvh, ch, items) 或 None。"""
    for t in spc_tiers:
        t["_img"] = decode_label_image(t.get("labelImage") or "")

    # 候选空白：从最上面一行开始逐行纳入，覆盖列数只增不减 → 左侧空白宽度越来越窄
    cands = []
    max_cols = 0
    for (ry, cnt) in std_rows:
        max_cols = max(max_cols, cnt)
        fx = area_x + max_cols * (S + g)
        fw = table_right - fx
        fh = ry + cell_h - table_top
        if fw > 0 and fh > 0:
            cands.append((fx, fw, fh))

    # 特殊等级越少，封面就可以放得越大：从大到小试，取第一个能放进右上空白区、
    # 且不遮挡其他等级封面的尺寸。上限：
    #   - 特殊等级 >= 5 个：不再放大，与普通等级一致（最多 S）；
    #   - 只有 1 个特殊等级：封面边长不超过普通等级封面的 2 倍；
    #   - 2~4 个：在 [S, 2×S] 之间随个数递减（1.75 / 1.5 / 1.25 × S）。
    n_sp = len(spc_tiers)
    if n_sp >= 5:
        max_sz, min_sz = S, 40
    elif n_sp == 1:
        max_sz, min_sz = max(40, int(S * 2.0)), 40
    else:
        factor = 2.0 - (n_sp - 1) * 0.25
        max_sz, min_sz = max(S, int(S * factor)), S
    cover_sizes = []
    sz = max_sz
    while sz >= min_sz:
        if sz not in cover_sizes:
            cover_sizes.append(sz)
        nxt = int(sz * 0.94)
        if nxt >= sz:
            nxt = sz - 1
        sz = nxt
    if S not in cover_sizes:
        # 确保标准封面尺寸也在候选里（能放下时至少与普通等级同尺寸）
        cover_sizes.append(S)
        cover_sizes.sort(reverse=True)

    label_h = max(36, int(S * 0.55))  # 等级图片大小：与普通等级数字相当

    def _try(Sp):
        gg = max(8, Sp // 10)
        lvh = max(18, int(Sp * 0.32))
        ch = Sp + lvh
        for (fx, fw, fh) in cands:
            bw, bh, items = _special_metrics(spc_tiers, Sp, fw, label_h)
            if bw <= fw and bh <= fh:
                return table_right - bw, table_top, Sp, gg, lvh, ch, items  # 整个表格右对齐
        return None

    chosen = None
    for Sp in cover_sizes:
        chosen = _try(Sp)
        if chosen:
            break
    if chosen:
        # 逐像素细调，把尺寸顶到「正好能放下」的最大值
        while chosen[2] < max_sz:
            nxt = _try(chosen[2] + 1)
            if not nxt:
                break
            chosen = nxt
        return chosen

    # 实在放不下：用最宽的候选区，封面临时缩小
    if cands:
        fx, fw, _fh = max(cands, key=lambda c: c[1])
        Sp = max(40, int(S * 0.55))
        gg = max(8, Sp // 10)
        lvh = max(18, int(Sp * 0.32))
        ch = Sp + lvh
        _bw, _bh, items = _special_metrics(spc_tiers, Sp, fw, label_h)
        return table_right - _bw, table_top, Sp, gg, lvh, ch, items
    return None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--input", required=True)
    ap.add_argument("--output", required=True)
    args = ap.parse_args()

    with open(args.input, "r", encoding="utf-8") as f:
        data = json.load(f)

    title = (data.get("title") or "").strip()
    add_desc = bool(data.get("addDescription", True))
    maker = (data.get("maker") or "").strip() or "雷人、牢达、DeepSeek"

    tiers = resolve(data.get("tiers", []))
    std_tiers = [t for t in tiers if t["kind"] == "standard"]
    per_tiers = [t for t in tiers if t["kind"] == "personal"]
    spc_tiers = [t for t in tiers if t["kind"] == "special"]
    # 个人差难度排序（从最简单到最难，配合行序翻转 → 左下最简单、右上最难）：
    #   1) 标签里出现 >10 的数（如 13+ - 0）→ 视为最简单的等级，排在最前；
    #   2) 其余按标签里的数字（区间平均值）从小到大排，数字越大越难：0-2 < 1-2 < ... < 5-6。
    def _personal_key(t):
        if has_big_number(t["label"]):
            return (0, 0.0)
        nums = [float(n) for n in re.findall(r"\d+(?:\.\d+)?", t["label"])]
        return (1, sum(nums) / len(nums) if nums else 0.0)

    per_groups = sorted(per_tiers, key=_personal_key)
    canvas = apply_overlay(load_bg())
    draw = ImageDraw.Draw(canvas)

    # ---- 纵向分区：标题 → 说明 → 难度表 ----
    title_end = MARGIN_TOP + (TITLE_H if title else 0)
    desc_top = title_end + 12
    desc_end = desc_top + (DESC_H if add_desc else 0)
    table_top = desc_end + 20
    table_bottom = CANVAS_H - MARGIN_BOTTOM - INNER_X
    H_table = table_bottom - table_top

    content_left = MARGIN_X + INNER_X
    content_right = CANVAS_W - MARGIN_X - INNER_X

    # 1) 标题（居中）
    if title:
        title_font = find_font(84, cjk=True, bold=True)
        draw.text(
            (CANVAS_W // 2, MARGIN_TOP + TITLE_H // 2),
            title,
            font=title_font,
            anchor="mm",
            fill=TEXT_COLOR,
        )

    # 2) 说明：第一段在左、第二段在右，各自居中
    if add_desc:
        desc_font = find_font(30, cjk=True)
        head_font = find_font(34, cjk=True)
        # 两列说明各自居中，中心位置比之前更靠近中间（参考图约 0.31 / 0.69）
        left_cx = content_left + int((content_right - content_left) * 0.31)
        right_cx = content_left + int((content_right - content_left) * 0.69)

        dy = desc_top + 20
        for seg in DESC_P1:
            draw_line_segments(draw, left_cx, dy, seg, desc_font)
            dy += 46

        dy = desc_top + 20
        for seg in DESC_P2_HEAD:
            draw_line_segments(draw, right_cx, dy, seg, head_font)
        dy += 52
        for seg in DESC_P2:
            draw_line_segments(draw, right_cx, dy, seg, desc_font)
            dy += 46
        draw_line_segments(draw, right_cx, dy, [(f"制表：{maker}", True)], desc_font)

    # 3) 难度表：标准难度在上、个人差难度在下
    area_x = TABLE_LEFT + LABEL_COL_W
    W_mid = TABLE_RIGHT - area_x
    SECTION_GAP = 46

    counts = [len(t["covers"]) for t in std_tiers]

    def _std_height(S):
        """标准难度在封面尺寸 S 下所需的最小高度（不含额外 tier_gap 分配）。"""
        g0 = max(8, S // 10)
        lv0 = max(18, int(S * 0.32))
        ch0 = S + lv0
        pr0 = max(1, (W_mid + g0) // (S + g0))
        gap0 = max(12, S // 5)
        rows0 = sum((c + pr0 - 1) // pr0 for c in counts)
        return rows0 * (ch0 + g0) + (len(counts) - 1) * gap0

    # 选择封面尺寸：
    #   - 标准难度与个人差难度共用同一个封面尺寸 S；
    #   - 只有个人差时，个人差自行选尺寸（上限 130）。
    per_S = per_h = 0
    common_S = None
    if std_tiers and per_tiers:
        for S in range(200, 59, -2):
            h_per, _rows, _, _info = personal_layout(per_groups, content_left, content_right, 0, S)
            h_std_avail = H_table - h_per - SECTION_GAP
            if h_std_avail > 0 and _std_height(S) <= h_std_avail:
                common_S = S
                per_S, per_h = S, h_per
                break
        if common_S is None:
            common_S = 60
            per_S = 60
            per_h, _, _, _ = personal_layout(per_groups, content_left, content_right, 0, 60)
    elif per_tiers:
        max_rows = 8
        max_h = H_table * 0.85
        chosen = None
        for S in range(130, 59, -2):
            h, rows, _, info = personal_layout(per_groups, content_left, content_right, 0, S)
            if rows <= max_rows and h <= max_h:
                chosen = (S, h, info)
                break
        if chosen is None:
            h, _, _, info = personal_layout(per_groups, content_left, content_right, 0, 60)
            chosen = (60, h, info)
        per_S, per_h, per_info = chosen

    H_std = H_table - ((per_h + SECTION_GAP) if per_tiers else 0)

    # 标准难度：左侧等级标签 + 右侧封面（封面下方标定数，Re:Master 加内边框）
    std_rows = []
    std_metrics = None
    if std_tiers:
        if common_S is not None:
            S = common_S
            g = max(8, S // 10)
            lv_h = max(18, int(S * 0.32))
            cell_h = S + lv_h
            per_row = max(1, (W_mid + g) // (S + g))
            base_gap = max(12, S // 5)
            extra = H_std - _std_height(S)
            tier_gap = base_gap + (min(extra // (len(counts) - 1), S) if len(counts) > 1 else 0)
        else:
            S, g, tier_gap, per_row, cell_h, lv_h = fit_layout(counts, W_mid, H_std)
        std_metrics = (S, g, cell_h, lv_h)
        # 标准等级数字字号：比原来大一些（约 0.72×封面尺寸，封顶 60）
        label_font = find_font(min(60, max(44, int(S * 0.72))))
        lv_font = find_font(max(16, int(S * 0.22)))

        y = table_top
        for t in std_tiers:
            rows = (len(t["covers"]) + per_row - 1) // per_row
            bh = rows * cell_h + (rows - 1) * g
            for r in range(rows):
                cnt = min(per_row, len(t["covers"]) - r * per_row)
                std_rows.append((y + r * (cell_h + g), cnt))
            draw.text(
                (TABLE_LEFT + LABEL_COL_W // 2, y + S // 2),
                t["label"],
                font=label_font,
                anchor="mm",
                fill=TEXT_COLOR,
            )
            cx = area_x
            cy = y
            for cover in t["covers"]:
                try:
                    im = Image.open(io.BytesIO(cover["data"])).convert("RGB").resize((S, S), Image.LANCZOS)
                except Exception:
                    im = Image.new("RGB", (S, S), (200, 200, 200))
                canvas.paste(im, (cx, cy))
                if cover["dif"] == "Re:Master":
                    bw = max(2, int(S * 0.06))
                    draw.rectangle([cx, cy, cx + S - 1, cy + S - 1], outline=REMASTER_BORDER, width=bw)
                draw_type_badge(draw, cx, cy, S, cover.get("type"))
                draw_lv_text(draw, cx + S // 2, cy + S + lv_h // 2, cover["lv"], lv_font)
                cx += S + g
                if cx + S > TABLE_RIGHT:
                    cx = area_x
                    cy += cell_h + g
            y += bh + tier_gap

    # 特殊等级：放在标准难度区的右上空白处（那里高难度歌少，空位大）
    if spc_tiers:
        placed = None
        if std_metrics:
            placed = place_specials(
                spc_tiers,
                std_rows,
                area_x,
                std_metrics[0],
                std_metrics[1],
                std_metrics[2],
                std_metrics[3],
                table_top,
                TABLE_RIGHT,
            )
        else:
            for t in spc_tiers:
                t["_img"] = decode_label_image(t.get("labelImage") or "")
            Sp = 74
            sp_g = max(8, Sp // 10)
            sp_lvh = max(18, int(Sp * 0.32))
            sp_ch = Sp + sp_lvh
            _bw, _bh, items = _special_metrics(spc_tiers, Sp, TABLE_RIGHT - area_x)
            placed = (TABLE_RIGHT - _bw, table_top, Sp, sp_g, sp_lvh, sp_ch, items)
        if placed:
            x0, y0, Sp, sp_g, sp_lvh, sp_ch, items = placed
            sp_lv_font = find_font(max(16, int(Sp * 0.22)))
            img_h = max(36, int((std_metrics[0] if std_metrics else Sp) * 0.55))
            gap_img = max(14, Sp // 4)
            for item in items:
                gy = y0 + item["y"]
                gx = x0 + item["x"]
                iw = item["iw"]
                img = item["img"]
                cx = gx
                cy = gy
                for idx, cover in enumerate(item["covers"]):
                    if idx > 0 and idx % item["cpr"] == 0:
                        cx = gx
                        cy += sp_ch + sp_g
                    try:
                        im = Image.open(io.BytesIO(cover["data"])).convert("RGB").resize((Sp, Sp), Image.LANCZOS)
                    except Exception:
                        im = Image.new("RGB", (Sp, Sp), (200, 200, 200))
                    canvas.paste(im, (cx, cy))
                    if cover["dif"] == "Re:Master":
                        bw = max(2, int(Sp * 0.06))
                        draw.rectangle([cx, cy, cx + Sp - 1, cy + Sp - 1], outline=REMASTER_BORDER, width=bw)
                    draw_type_badge(draw, cx, cy, Sp, cover.get("type"))
                    draw_lv_text(draw, cx + Sp // 2, cy + Sp + sp_lvh // 2, cover["lv"], sp_lv_font)
                    cx += Sp + sp_g
                # 等级图片放在封面的右边
                if img is not None and iw > 0:
                    try:
                        im_res = img.resize((iw, img_h), Image.LANCZOS)
                        ix = gx + item["cw"] + (gap_img if item["covers"] else 0)
                        canvas.paste(im_res, (ix, gy + (sp_ch - img_h) // 2), im_res)
                    except Exception:
                        pass

    # 个人差难度：放在标准难度下方
    if per_tiers:
        per_top = table_bottom - per_h
        _, _, placements, info = personal_layout(
            per_groups, content_left, content_right, per_top, per_S, flip_rows=True
        )
        for kind, px, py, payload, w in placements:
            if kind == "cover":
                try:
                    im = Image.open(io.BytesIO(payload["data"])).convert("RGB").resize((per_S, per_S), Image.LANCZOS)
                except Exception:
                    im = Image.new("RGB", (per_S, per_S), (200, 200, 200))
                canvas.paste(im, (px, py))
                if payload["dif"] == "Re:Master":
                    bw = max(2, int(per_S * 0.06))
                    draw.rectangle([px, py, px + per_S - 1, py + per_S - 1], outline=REMASTER_BORDER, width=bw)
                draw_type_badge(draw, px, py, per_S, payload.get("type"))
                draw_lv_text(draw, px + per_S // 2, py + per_S + info["lv_h"] // 2, payload["lv"], info["lv_font"])
            else:
                draw.text((px, py + per_S // 2), payload, font=info["label_font"], anchor="lm", fill=TEXT_COLOR)

    canvas.save(args.output)
    print(f"ok {canvas.width}x{canvas.height} std={len(std_tiers)} personal={len(per_tiers)} special={len(spc_tiers)}")


if __name__ == "__main__":
    main()
