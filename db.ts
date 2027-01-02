// SQLite 单文件数据库：存储歌曲数据（前端只读，不写入）。
// 数据库文件：data/songs.db（SQLite 单文件，无需独立数据库服务）

import { Database } from "bun:sqlite";
import { mkdirSync, readFileSync } from "node:fs";
import { join } from "node:path";

export interface Song {
  id: string;
  shortId: string;
  dif: string;
  type: string;
  title: string;
  artist: string;
  wholebpm: string;
  bg: string;
  lv: string;
  des: string;
  version: string;
}

const DATA_DIR = join(import.meta.dir, "data");
const DB_PATH = join(DATA_DIR, "songs.db");
const SCHEMA_PATH = join(import.meta.dir, "schema.sql");

mkdirSync(DATA_DIR, { recursive: true });

export const db = new Database(DB_PATH, { create: true });
db.run(readFileSync(SCHEMA_PATH, "utf-8"));

const listStmt = db.query("SELECT * FROM songs ORDER BY shortId");
const getStmt = db.query("SELECT * FROM songs WHERE id = ?");
const countStmt = db.query("SELECT COUNT(*) AS c FROM songs");

export function listSongs(): Song[] {
  return listStmt.all() as Song[];
}

export function listSongsPaged(offset: number, limit: number): Song[] {
  return db
    .query("SELECT * FROM songs ORDER BY shortId LIMIT ? OFFSET ?")
    .all(limit, offset) as Song[];
}

export function getSong(id: string): Song | undefined {
  return getStmt.get(id) as Song | undefined;
}

export function countSongs(): number {
  const row = countStmt.get() as { c: number };
  return row.c;
}

const getCoverStmt = db.query("SELECT data FROM covers WHERE shortId = ?");

export function getCover(shortId: string): Uint8Array | null {
  const row = getCoverStmt.get(shortId) as { data: Uint8Array } | undefined;
  return row ? row.data : null;
}

const getThumbStmt = db.query("SELECT data FROM thumbs WHERE shortId = ?");

/** 封面缩略图（WebP，由 make_thumbs.py 生成）；老数据没有时返回 null */
export function getThumb(shortId: string): Uint8Array | null {
  const row = getThumbStmt.get(shortId) as { data: Uint8Array } | undefined;
  return row ? row.data : null;
}

// ---- 默认特殊等级（葱、盒子 ...）：与歌曲数据一样存放在 SQLite 中 ----

export interface SpecialTier {
  id: string;
  name: string;
  ord: number;
}

const listSpecialStmt = db.query("SELECT id, name, ord FROM special_tiers ORDER BY ord, id");
const getSpecialDataStmt = db.query("SELECT data FROM special_tiers WHERE id = ?");

export function listSpecialTiers(): SpecialTier[] {
  return listSpecialStmt.all() as SpecialTier[];
}

export function getSpecialTierImage(id: string): Uint8Array | null {
  const row = getSpecialDataStmt.get(id) as { data: Uint8Array } | undefined;
  return row ? row.data : null;
}

const getSpecialThumbStmt = db.query("SELECT data FROM special_thumbs WHERE id = ?");

/** 默认特殊等级缩略图（WebP，由 make_thumbs.py 生成）；没有时返回 null（调用方可回退原图） */
export function getSpecialTierThumb(id: string): Uint8Array | null {
  const row = getSpecialThumbStmt.get(id) as { data: Uint8Array } | undefined;
  return row ? row.data : null;
}
