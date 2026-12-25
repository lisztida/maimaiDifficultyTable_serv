# 生成难度表图片：读取 tiers JSON + 选项，从 SQLite 取封面，拼到固定尺寸背景上。
# 用法：python generate_table.py --input <tiers.json> --output <out.png>

import argparse
import io
import json
import os
import re
import sqlite3

from PIL import Image, ImageDraw, ImageFont

ROOT = os.path.dirname(os.path.abspath(__file__))
DB_PATH = os.path.join(ROOT, "data", "songs.db")
BG_PATH = os.path.join(ROOT, "..", "..", "servPlan", "bg1.png")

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
TEXT_COLOR = (82, 30, 76)
REMASTER_BORDER = (220, 188, 247)  # #dcbcf7

DESC_P1 = [
    "本表是参考排行榜数据、分析谱面特点得出",
    "在充分研究且游玩谱面的前提下",
    "主要针对达成100.5左右 成绩的相对难度",
    "当然对于想达成其他水准成绩的玩家，此表仍有参考价值",
]
DESC_P2_HEAD = "个人差因素说明"
DESC_P2 = [
    "例如表上标为3档的歌，体感为2或4档 均为正常现象",
    "体感超出正常范围可视作个人的擅长/不擅长曲目",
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


def find_font(size: int, cjk: bool = False):
    if cjk:
        candidates = [
            r"C:\Windows\Fonts\msyh.ttc",
            r"C:\Windows\Fonts\msyhbd.ttc",
            r"C:\Windows\Fonts\simhei.ttf",
            r"C:\Windows\Fonts\meiryo.ttc",
        ]
    else:
        candidates = [
            r"C:\Windows\Fonts\arialbd.ttf",
            r"C:\Windows\Fonts\arial.ttf",
            r"C:\Windows\Fonts\segoeuib.ttf",
        ]
    for p in candidates:
        if os.path.exists(p):
            try:
                return ImageFont.truetype(p, size)
            except Exception:
                continue
    return ImageFont.load_default()


def resolve(tiers):
    """返回 [{label, covers:[{data, lv, dif}], kind}]，kind 为 standard / personal。"""
    conn = sqlite3.connect(DB_PATH)
    out = []
    for tier in tiers:
        label = (tier.get("label") or "").strip()
        if is_standard_label(label):
            kind = "standard"
        elif is_personal_label(label):
            kind = "personal"
        else:
            continue
        covers = []
        for sid in tier.get("images", []):
            row = conn.execute("SELECT shortId, lv, dif FROM songs WHERE id = ?", (sid,)).fetchone()
            if not row:
                continue
            short_id, lv, dif = row
            blob = conn.execute("SELECT data FROM covers WHERE shortId = ?", (short_id,)).fetchone()
            if not blob:
                continue
            covers.append({"data": blob[0], "lv": lv, "dif": dif})
        if covers:
            out.append({"label": label, "covers": covers, "kind": kind})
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


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--input", required=True)
    ap.add_argument("--output", required=True)
    args = ap.parse_args()

    with open(args.input, "r", encoding="utf-8") as f:
        data = json.load(f)

    title = (data.get("title") or "").strip()
    add_desc = bool(data.get("addDescription", True))
    maker = (data.get("maker") or "").strip() or "雷人、牢达"

    tiers = resolve(data.get("tiers", []))
    std_tiers = [t for t in tiers if t["kind"] == "standard"]
    per_tiers = [t for t in tiers if t["kind"] == "personal"]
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
        title_font = find_font(84, cjk=True)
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
        left_cx = content_left + (content_right - content_left) // 4
        right_cx = content_left + (content_right - content_left) * 3 // 4

        left_lines = DESC_P1
        right_head = DESC_P2_HEAD
        right_lines = DESC_P2 + [f"制表：{maker}"]

        dy = desc_top + 20
        for ln in left_lines:
            draw.text((left_cx, dy), ln, font=desc_font, anchor="mm", fill=TEXT_COLOR)
            dy += 46

        dy = desc_top + 20
        draw.text((right_cx, dy), right_head, font=head_font, anchor="mm", fill=TEXT_COLOR)
        dy += 52
        for ln in right_lines:
            draw.text((right_cx, dy), ln, font=desc_font, anchor="mm", fill=TEXT_COLOR)
            dy += 46

    # 3) 难度表：标准难度在上、个人差难度在下
    area_x = TABLE_LEFT + LABEL_COL_W
    W_mid = TABLE_RIGHT - area_x
    SECTION_GAP = 46

    # 先确定个人差难度区域的高度（尽量 2 行内、不超过表格高度的 32%）
    per_S = per_h = 0
    if per_tiers:
        max_rows = 2 if std_tiers else 8
        max_h = H_table * (0.32 if std_tiers else 0.85)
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
    if std_tiers:
        counts = [len(t["covers"]) for t in std_tiers]
        S, g, tier_gap, per_row, cell_h, lv_h = fit_layout(counts, W_mid, H_std)
        label_font = find_font(max(32, int(S * 0.5)))
        lv_font = find_font(max(16, int(S * 0.22)))

        y = table_top
        for t in std_tiers:
            rows = (len(t["covers"]) + per_row - 1) // per_row
            bh = rows * cell_h + (rows - 1) * g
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
                draw.text((cx + S // 2, cy + S + lv_h // 2), cover["lv"], font=lv_font, anchor="mm", fill=TEXT_COLOR)
                cx += S + g
                if cx + S > TABLE_RIGHT:
                    cx = area_x
                    cy += cell_h + g
            y += bh + tier_gap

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
                draw.text(
                    (px + per_S // 2, py + per_S + info["lv_h"] // 2),
                    payload["lv"],
                    font=info["lv_font"],
                    anchor="mm",
                    fill=TEXT_COLOR,
                )
            else:
                draw.text((px, py + per_S // 2), payload, font=info["label_font"], anchor="lm", fill=TEXT_COLOR)

    canvas.save(args.output)
    print(f"ok {canvas.width}x{canvas.height} std={len(std_tiers)} personal={len(per_tiers)}")


if __name__ == "__main__":
    main()
