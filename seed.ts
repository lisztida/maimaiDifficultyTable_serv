// 种子脚本：数据库为空时，从 seed.sql 填充初始测试数据。

import { readFileSync } from "node:fs";
import { join } from "node:path";
import { countSongs, db } from "./db";

const SEED_PATH = join(import.meta.dir, "seed.sql");

export function seedIfEmpty(): void {
  if (countSongs() > 0) return;
  db.run(readFileSync(SEED_PATH, "utf-8"));
  console.log(`已填充 ${countSongs()} 条歌曲数据`);
}

if (import.meta.main) {
  seedIfEmpty();
  console.log(`当前歌曲数量：${countSongs()}`);
}
