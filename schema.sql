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
