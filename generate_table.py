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
LABEL_COL_W = 340   # 左侧等级标签列宽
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


def is_valid_label(label: str) -> bool:
    return bool(re.fullmatch(r"\d+(\.\d+)?\+?", (label or "").strip()))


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
    """返回 [{label, covers:[{data, lv, dif}]}]，过滤非法等级与无封面歌曲。"""
    conn = sqlite3.connect(DB_PATH)
    out = []
    for tier in tiers:
        label = (tier.get("label") or "").strip()
        if not is_valid_label(label):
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
            out.append({"label": label, "covers": covers})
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

    # 3) 难度表：左侧等级标签 + 右侧封面（封面下方标定数，Re:Master 加内边框）
    area_x = content_left + LABEL_COL_W
    W_mid = content_right - area_x
    if tiers:
        counts = [len(t["covers"]) for t in tiers]
        S, g, tier_gap, per_row, cell_h, lv_h = fit_layout(counts, W_mid, H_table)
        label_font = find_font(max(32, int(S * 0.5)))
        lv_font = find_font(max(16, int(S * 0.22)))

        y = table_top
        for t in tiers:
            rows = (len(t["covers"]) + per_row - 1) // per_row
            bh = rows * cell_h + (rows - 1) * g
            draw.text(
                (content_left + LABEL_COL_W // 2, y + S // 2),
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
                if cx + S > content_right:
                    cx = area_x
                    cy += cell_h + g
            y += bh + tier_gap

    canvas.save(args.output)
    print(f"ok {canvas.width}x{canvas.height} {len(tiers)} tiers")


if __name__ == "__main__":
    main()
