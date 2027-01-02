# 解析 resource/ 下的 maimai 版本包，更新 SQLite 数据库（songs 表 + covers 表）。
# 封面图以 BLOB 存入 covers 表，不落盘。用法：python import.py（或 bun run import）

import os
import re
import sqlite3
import zipfile

ROOT = os.path.dirname(os.path.abspath(__file__))
RESOURCE_DIR = os.path.join(ROOT, "..", "..", "resource")
SERVPLAN_DIR = os.path.join(ROOT, "..", "..", "servPlan")
DATA_DIR = os.path.join(ROOT, "data")
DB_PATH = os.path.join(DATA_DIR, "songs.db")

# 默认特殊等级：servPlan 下的图片 → special_tiers 表（与歌曲数据一样存入 SQLite）
SPECIAL_TIER_FILES = [
    ("cong", "葱", "葱.png"),
    ("fengbanxi", "逢板茜大头", "逢板茜大头.png"),
    ("hezi", "盒子", "盒子.png"),
    ("longtou", "龙头", "龙头.png"),
    ("moguitou", "魔鬼头", "魔鬼头.png"),
    ("shengdanshu", "圣诞树", "圣诞树.png"),
]

SCHEMA = """
CREATE TABLE IF NOT EXISTS songs (
  id        TEXT PRIMARY KEY,
  shortId   TEXT NOT NULL,
  dif       TEXT NOT NULL,
  type      TEXT NOT NULL,
  title     TEXT NOT NULL,
  artist    TEXT NOT NULL,
  wholebpm  TEXT NOT NULL,
  bg        TEXT NOT NULL,
  lv        TEXT NOT NULL,
  des       TEXT NOT NULL,
  version   TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS covers (
  shortId TEXT PRIMARY KEY,
  data    BLOB NOT NULL
);

CREATE TABLE IF NOT EXISTS special_tiers (
  id    TEXT PRIMARY KEY,
  name  TEXT NOT NULL,
  ord   INTEGER NOT NULL DEFAULT 0,
  data  BLOB NOT NULL
);

CREATE TABLE IF NOT EXISTS thumbs (
  shortId TEXT PRIMARY KEY,
  data    BLOB NOT NULL
);

CREATE TABLE IF NOT EXISTS special_thumbs (
  id   TEXT PRIMARY KEY,
  data BLOB NOT NULL
);
"""


def parse_zip_name(filename: str):
    m = re.match(r"^(\d+)\s+(.+)\.zip$", filename)
    if not m:
        return None, None
    return int(m.group(1)), m.group(2)


def parse_maidata(text: str):
    def get(key: str):
        m = re.search(rf"&{re.escape(key)}=([^\r\n]*)", text)
        return m.group(1).strip() if m else None

    return {
        "shortid": get("shortid"),
        "title": get("title"),
        "artist": get("artist"),
        "wholebpm": get("wholebpm"),
        "lv5": get("lv_5"),
        "des5": get("des_5"),
        "lv6": get("lv_6"),
        "des6": get("des_6"),
    }


def determine_type(version_index: int, title: str):
    # [SD] 标记：标题去掉 [SD]，类型为 Standard。
    if "[SD]" in title:
        return "Standard", title.replace("[SD]", "").strip()
    return ("DX" if version_index >= 13 else "Standard"), title


def normalize_lv(lv):
    """把定数统一成小数：'N+' -> N.7，'N' -> N.0，'14.5' -> 14.5。"""
    if not lv:
        return None
    lv = lv.strip()
    m = re.match(r"^(\d+)\+$", lv)
    if m:
        return float(m.group(1)) + 0.7
    m = re.match(r"^(\d+)$", lv)
    if m:
        return float(m.group(1))
    try:
        return float(lv)
    except ValueError:
        return None


def main():
    os.makedirs(DATA_DIR, exist_ok=True)

    conn = sqlite3.connect(DB_PATH)
    conn.executescript(SCHEMA)
    conn.execute("DELETE FROM songs")
    conn.execute("DELETE FROM covers")

    records = []
    covers_count = 0
    skipped = 0

    for filename in sorted(os.listdir(RESOURCE_DIR)):
        if not filename.lower().endswith(".zip"):
            continue
        version_index, version = parse_zip_name(filename)
        if version_index is None:
            print(f"[skip] {filename}")
            continue

        zip_path = os.path.join(RESOURCE_DIR, filename)
        print(f"[parse] {filename}  (version={version})")

        with zipfile.ZipFile(zip_path) as z:
            names = set(z.namelist())
            for entry in names:
                if not entry.endswith("/maidata.txt"):
                    continue
                folder = entry[: -len("maidata.txt")]
                try:
                    text = z.read(entry).decode("utf-8", errors="replace")
                except Exception as exc:
                    print(f"  [error] read {entry}: {exc}")
                    skipped += 1
                    continue

                d = parse_maidata(text)
                if not d["shortid"]:
                    skipped += 1
                    continue

                type_name, title = determine_type(version_index, d["title"] or "")

                lv5 = normalize_lv(d["lv5"]) if d["lv5"] is not None else None
                lv6 = normalize_lv(d["lv6"]) if d["lv6"] is not None else None

                # 只保留定数 >= 14 的谱面
                keep5 = lv5 is not None and lv5 >= 14.0
                keep6 = lv6 is not None and lv6 >= 14.0
                if not keep5 and not keep6:
                    continue

                # 封面存入 covers 表（同一首歌 Master/Re:Master 共用一张）
                bg_path = f"/covers/{d['shortid']}.png"
                bg_entry = folder + "bg.png"
                if bg_entry in names:
                    try:
                        data = z.read(bg_entry)
                        conn.execute(
                            "INSERT OR REPLACE INTO covers (shortId, data) VALUES (?, ?)",
                            (d["shortid"], sqlite3.Binary(data)),
                        )
                        covers_count += 1
                    except Exception as exc:
                        print(f"  [error] cover {d['shortid']}: {exc}")

                if keep5:
                    records.append((
                        f"{d['shortid']}_5", d["shortid"], "Master", type_name, title,
                        d["artist"] or "", d["wholebpm"] or "", bg_path,
                        f"{lv5:.1f}", d["des5"] or "", version,
                    ))
                if keep6:
                    records.append((
                        f"{d['shortid']}_6", d["shortid"], "Re:Master", type_name, title,
                        d["artist"] or "", d["wholebpm"] or "", bg_path,
                        f"{lv6:.1f}", d["des6"] or "", version,
                    ))

    conn.executemany(
        "INSERT INTO songs (id, shortId, dif, type, title, artist, wholebpm, bg, lv, des, version) "
        "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        records,
    )

    # 默认特殊等级图片
    conn.execute("DELETE FROM special_tiers")
    special_count = 0
    for i, (sid, name, filename) in enumerate(SPECIAL_TIER_FILES):
        img_path = os.path.join(SERVPLAN_DIR, filename)
        if not os.path.exists(img_path):
            print(f"[warn] 缺少特殊等级图片：{filename}")
            continue
        with open(img_path, "rb") as f:
            data = f.read()
        conn.execute(
            "INSERT OR REPLACE INTO special_tiers (id, name, ord, data) VALUES (?, ?, ?, ?)",
            (sid, name, i, sqlite3.Binary(data)),
        )
        special_count += 1

    conn.commit()
    conn.close()

    print(f"\n共解析出 {len(records)} 条谱面记录（跳过 {skipped} 个异常条目），封面 {covers_count} 张")
    print(f"特殊等级 {special_count} 个")
    print(f"数据库已更新：{DB_PATH}")

    # 生成封面缩略图（thumbs 表）；需要 Pillow。没有 Pillow 就跳过，之后可单独跑 make_thumbs.py
    try:
        import make_thumbs

        make_thumbs.main()
    except Exception as exc:
        print(f"[warn] 缩略图生成跳过：{exc}")
        print("       安装 Pillow 后运行：python3 make_thumbs.py")


if __name__ == "__main__":
    main()
