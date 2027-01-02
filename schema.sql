-- 歌曲/谱面数据表（前端只读，不写入）
CREATE TABLE IF NOT EXISTS songs (
  id        TEXT PRIMARY KEY,
  shortId   TEXT NOT NULL,
  dif       TEXT NOT NULL,   -- Master | Re:Master
  type      TEXT NOT NULL,   -- Standard | DX
  title     TEXT NOT NULL,
  artist    TEXT NOT NULL,
  wholebpm  TEXT NOT NULL,
  bg        TEXT NOT NULL,   -- 卡片图片路径
  lv        TEXT NOT NULL,
  des       TEXT NOT NULL,   -- 谱师
  version   TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS covers (
  shortId TEXT PRIMARY KEY,
  data    BLOB NOT NULL
);

-- 默认特殊等级表（与歌曲数据一样存入 SQLite）：data 为等级图片的 PNG 原始字节
CREATE TABLE IF NOT EXISTS special_tiers (
  id    TEXT PRIMARY KEY,      -- 如 cong / hezi
  name  TEXT NOT NULL,         -- 如 葱 / 盒子
  ord   INTEGER NOT NULL DEFAULT 0,
  data  BLOB NOT NULL
);

-- 缩略图：封面原图太大（平均约 600KB），前端列表用小图（由 make_thumbs.py 生成，WebP 200×200）
CREATE TABLE IF NOT EXISTS thumbs (
  shortId TEXT PRIMARY KEY,
  data    BLOB NOT NULL
);

-- 默认特殊等级缩略图（WebP，由 make_thumbs.py 生成；弹窗预览 / 等级标签用）
CREATE TABLE IF NOT EXISTS special_thumbs (
  id   TEXT PRIMARY KEY,
  data BLOB NOT NULL
);
