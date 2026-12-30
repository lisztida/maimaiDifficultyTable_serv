# 为 covers 表里的封面生成缩略图（WebP 300×300），写入 thumbs 表。
# 前端列表只显示 72~150px 的卡片，原图（平均 600KB）太大；用缩略图（平均 ~17KB）可大幅加快首屏加载。
# 用法：python3 make_thumbs.py   （或 bun run thumbs；需要 Pillow）
# 重新导入歌曲后（import.py）会自动尝试调用本脚本。

import io
import os
import sqlite3

from PIL import Image

ROOT = os.path.dirname(os.path.abspath(__file__))
DB_PATH = os.environ.get("MAIMAI_DB") or os.path.join(ROOT, "data", "songs.db")

THUMB_SIZE = 300      # 缩略图边长（2 倍屏下 150px 显示也够清晰）
WEBP_QUALITY = 80

SCHEMA = """
CREATE TABLE IF NOT EXISTS thumbs (
  shortId TEXT PRIMARY KEY,
  data    BLOB NOT NULL
);
"""


def make_thumb(data: bytes) -> bytes:
    """把封面原图缩成 THUMB_SIZE 见方的 WebP 字节。"""
    im = Image.open(io.BytesIO(data)).convert("RGB")
    im.thumbnail((THUMB_SIZE, THUMB_SIZE), Image.LANCZOS)
    buf = io.BytesIO()
    im.save(buf, format="WEBP", quality=WEBP_QUALITY, method=4)
    return buf.getvalue()


def main():
    conn = sqlite3.connect(DB_PATH)
    conn.executescript(SCHEMA)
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

    conn.commit()
    conn.close()

    if ok:
        print(
            f"缩略图 {ok}/{len(rows)} 张：{total_orig / 1048576:.1f} MB → {total_thumb / 1048576:.1f} MB"
            f"（平均 {total_thumb / ok / 1024:.1f} KB/张）"
        )
    print(f"已写入 thumbs 表：{DB_PATH}")
    return ok


if __name__ == "__main__":
    main()
