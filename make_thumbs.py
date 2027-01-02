# 生成缩略图：
#   - covers → thumbs 表（WebP 200×200，封面/歌曲卡片用）
#   - special_tiers → special_thumbs 表（WebP，最大边 200px，保留 alpha；特殊等级弹窗/等级标签用）
# 原图太大（封面平均 600KB；逢板茜大头 787KB），前端用缩略图可大幅加快加载。
# 用法：python3 make_thumbs.py   （或 bun run thumbs；需要 Pillow）
# 重新导入歌曲后（import.py）会自动尝试调用本脚本。

import io
import os
import sqlite3

from PIL import Image

ROOT = os.path.dirname(os.path.abspath(__file__))
DB_PATH = os.environ.get("MAIMAI_DB") or os.path.join(ROOT, "data", "songs.db")

THUMB_SIZE = 200           # 封面缩略图边长（标准卡 72px，2 倍屏 144px 够用）
WEBP_QUALITY = 72

SPECIAL_THUMB_SIZE = 200   # 特殊等级图片最大边
SPECIAL_WEBP_QUALITY = 85

SCHEMA = """
CREATE TABLE IF NOT EXISTS thumbs (
  shortId TEXT PRIMARY KEY,
  data    BLOB NOT NULL
);

CREATE TABLE IF NOT EXISTS special_thumbs (
  id   TEXT PRIMARY KEY,
  data BLOB NOT NULL
);
"""


def _to_webp(im: Image.Image, quality: int) -> bytes:
    buf = io.BytesIO()
    im.save(buf, format="WEBP", quality=quality, method=4)
    return buf.getvalue()


def make_thumb(data: bytes) -> bytes:
    """把封面原图缩成 THUMB_SIZE 见方的 WebP 字节。"""
    im = Image.open(io.BytesIO(data)).convert("RGB")
    im.thumbnail((THUMB_SIZE, THUMB_SIZE), Image.LANCZOS)
    return _to_webp(im, WEBP_QUALITY)


def make_special_thumb(data: bytes) -> bytes:
    """特殊等级图片：多为带透明的小图 + 个别大图，保留 alpha，最大边缩到 SPECIAL_THUMB_SIZE。"""
    im = Image.open(io.BytesIO(data)).convert("RGBA")
    im.thumbnail((SPECIAL_THUMB_SIZE, SPECIAL_THUMB_SIZE), Image.LANCZOS)
    return _to_webp(im, SPECIAL_WEBP_QUALITY)


def main():
    conn = sqlite3.connect(DB_PATH)
    conn.executescript(SCHEMA)

    # 1) 封面缩略图
    rows = conn.execute("SELECT shortId, data FROM covers").fetchall()
    conn.execute("DELETE FROM thumbs")

    total_orig = 0
    total_thumb = 0
    ok = 0
    for short_id, data in rows:
        try:
            thumb = make_thumb(data)
        except Exception as exc:  # 单张失败不影响其它
            print(f"[warn] {short_id}: {exc}")
            continue
        conn.execute(
            "INSERT OR REPLACE INTO thumbs (shortId, data) VALUES (?, ?)",
            (short_id, sqlite3.Binary(thumb)),
        )
        total_orig += len(data)
        total_thumb += len(thumb)
        ok += 1

    # 2) 特殊等级缩略图
    srows = conn.execute("SELECT id, data FROM special_tiers").fetchall()
    conn.execute("DELETE FROM special_thumbs")
    s_orig = 0
    s_total = 0
    s_ok = 0
    for tid, data in srows:
        try:
            thumb = make_special_thumb(data)
        except Exception as exc:
            print(f"[warn] special {tid}: {exc}")
            continue
        conn.execute(
            "INSERT OR REPLACE INTO special_thumbs (id, data) VALUES (?, ?)",
            (tid, sqlite3.Binary(thumb)),
        )
        s_orig += len(data)
        s_total += len(thumb)
        s_ok += 1

    conn.commit()
    conn.close()

    if ok:
        print(
            f"封面缩略图 {ok}/{len(rows)} 张：{total_orig / 1048576:.1f} MB → {total_thumb / 1048576:.1f} MB"
            f"（平均 {total_thumb / ok / 1024:.1f} KB/张）"
        )
    if s_ok:
        print(
            f"特殊等级缩略图 {s_ok}/{len(srows)} 张：{s_orig / 1024:.0f} KB → {s_total / 1024:.1f} KB"
        )
    print(f"已写入 thumbs / special_thumbs 表：{DB_PATH}")
    return ok


if __name__ == "__main__":
    main()
