// 歌曲数据只读 API 服务器（Bun + SQLite）+ 难度表生成
//
// 生产部署（见 onlinePlan/onlinePlan.md，方案 A）：
//   - 默认只监听 127.0.0.1（由 Caddy 反向代理对外），可用 HOST 覆盖
//   - 前端与 API 同域部署，默认不发送 CORS 头；需要跨域时设置 ALLOWED_ORIGIN
//   - /api/generate-table：请求体大小限制 + 参数校验 + 按 IP 限流 + 并发上限 + 超时

import { existsSync, readdirSync } from "node:fs";
import { join } from "node:path";
import {
  countSongs,
  getCover,
  getSong,
  getSpecialTierImage,
  getSpecialTierThumb,
  getThumb,
  listSongsPaged,
  listSpecialTiers,
} from "./db";
import { seedIfEmpty } from "./seed";

seedIfEmpty();

const ROOT = import.meta.dir;
const PORT = Number(process.env.PORT ?? 3001);
const HOST = process.env.HOST ?? "127.0.0.1";

// 默认同域部署（不需要 CORS）；需要允许其它域名跨域时设置 ALLOWED_ORIGIN
const ALLOWED_ORIGIN = (process.env.ALLOWED_ORIGIN ?? "").trim();
const CORS: Record<string, string> = ALLOWED_ORIGIN
  ? {
      "Access-Control-Allow-Origin": ALLOWED_ORIGIN,
      "Access-Control-Allow-Methods": "GET, POST, OPTIONS",
      "Access-Control-Allow-Headers": "Content-Type",
      Vary: "Origin",
    }
  : {};

// 缓存头：封面 / 特殊等级图片内容固定；只读接口缓存 5 分钟；生成结果不缓存
const CACHE_IMMUTABLE = "public, max-age=2592000, immutable";
const CACHE_API = "public, max-age=300";

function json(data: unknown, status = 200, headers: Record<string, string> = {}): Response {
  return new Response(JSON.stringify(data), {
    status,
    headers: { "Content-Type": "application/json; charset=utf-8", ...CORS, ...headers },
  });
}

// 前端卡片统一用缩略图（WebP 200×200，平均 ~10KB；原图平均 ~600KB）。
// 原图接口 /covers/* 保留；缩略图由 make_thumbs.py 生成到 thumbs 表。
function withThumbBg<T extends { shortId: string }>(song: T): T {
  return { ...song, bg: `/thumbs/${encodeURIComponent(song.shortId)}.webp` };
}

// ---- 找到带 Pillow 的 Python（优先环境变量，其次 PATH，再次 DSH 内置运行时）----
let pythonCache: string | null = null;

function findPython(): string {
  if (pythonCache) return pythonCache;
  const candidates: string[] = [];
  if (process.env.PYTHON) candidates.push(process.env.PYTHON);
  if (process.platform === "win32") candidates.push("python");
  else candidates.push("python3", "python");
  const home = process.env.USERPROFILE ?? process.env.HOME ?? "";
  const runtimes = join(home, ".dsh", "dsh-runtimes");
  try {
    if (existsSync(runtimes)) {
      for (const dir of readdirSync(runtimes)) {
        const exe = process.platform === "win32" ? "python.exe" : "python";
        const p = join(runtimes, dir, "dependencies", "python", exe);
        if (existsSync(p)) candidates.push(p);
      }
    }
  } catch {
    // 忽略发现失败
  }
  for (const c of candidates) {
    try {
      const check = Bun.spawnSync([c, "-c", "import PIL"], { stdout: "ignore", stderr: "ignore" });
      if (check.exitCode === 0) {
        pythonCache = c;
        return c;
      }
    } catch {
      // 继续尝试下一个
    }
  }
  return "python";
}

// ---- 难度表生成：各项限制（可用环境变量覆盖）----

const MAX_BODY_BYTES = Number(process.env.MAX_BODY_BYTES ?? 4 * 1024 * 1024); // 4MB
const MAX_TIERS = Number(process.env.MAX_TIERS ?? 60);
const MAX_IMAGES = Number(process.env.MAX_IMAGES ?? 600);
const MAX_LABEL_IMAGE_CHARS = Number(process.env.MAX_LABEL_IMAGE_CHARS ?? 2 * 1024 * 1024);
const MAX_LV_CHARS = 16;
const MAX_TEXT_CHARS = 200;

const GEN_MAX_CONCURRENT = Number(process.env.GEN_MAX_CONCURRENT ?? 1);
const GEN_QUEUE_MAX = Number(process.env.GEN_QUEUE_MAX ?? 8);
const GEN_TIMEOUT_MS = Number(process.env.GEN_TIMEOUT_MS ?? 45000);
const GEN_RATE_LIMIT = Number(process.env.GEN_RATE_LIMIT ?? 5); // 每窗口每 IP 次数
const GEN_RATE_WINDOW_MS = Number(process.env.GEN_RATE_WINDOW_MS ?? 60000);

function clientIp(req: Request): string {
  return (
    req.headers.get("cf-connecting-ip")?.trim() ||
    req.headers.get("x-forwarded-for")?.split(",")[0]?.trim() ||
    req.headers.get("x-real-ip")?.trim() ||
    "local"
  );
}

// 简单的滑动窗口限流（进程内存；单实例部署足够）
const genHits = new Map<string, number[]>();

function checkRateLimit(ip: string): { ok: true } | { ok: false; retryAfter: number } {
  const now = Date.now();
  const list = (genHits.get(ip) ?? []).filter((t) => now - t < GEN_RATE_WINDOW_MS);
  if (list.length >= GEN_RATE_LIMIT) {
    genHits.set(ip, list);
    const retryAfter = Math.max(1, Math.ceil((GEN_RATE_WINDOW_MS - (now - list[0])) / 1000));
    return { ok: false, retryAfter };
  }
  list.push(now);
  genHits.set(ip, list);
  if (genHits.size > 500) {
    for (const [k, v] of genHits) {
      if (!v.some((t) => now - t < GEN_RATE_WINDOW_MS)) genHits.delete(k);
    }
  }
  return { ok: true };
}

// 生成任务的并发信号量：最多同时 N 个，超出排队（最多 GEN_QUEUE_MAX 个）
class Semaphore {
  private active = 0;
  private queue: Array<() => void> = [];

  constructor(private readonly max: number, private readonly maxQueue: number) {}

  /** 取槽位；已满且排队已满时返回 null。拿到的 release 必须调用。 */
  tryAcquire(): Promise<() => void> | null {
    if (this.active < this.max) {
      this.active++;
      return Promise.resolve(this.makeRelease());
    }
    if (this.queue.length >= this.maxQueue) return null;
    return new Promise((resolve) => {
      this.queue.push(() => resolve(this.makeRelease()));
    });
  }

  private makeRelease(): () => void {
    let released = false;
    return () => {
      if (released) return;
      released = true;
      const next = this.queue.shift();
      if (next) next(); // 槽位直接交给排队中的下一个，active 不变
      else this.active--;
    };
  }
}

const genSlots = new Semaphore(GEN_MAX_CONCURRENT, GEN_QUEUE_MAX);

interface GenerateTier {
  label: string;
  images: string[];
  labelImage: string | null;
  lvOverrides: Record<string, string>;
}

type ValidateResult =
  | { ok: true; tiers: GenerateTier[]; title: string; addDescription: boolean; maker: string }
  | { ok: false; error: string };

function validateGenerateBody(body: unknown): ValidateResult {
  if (!body || typeof body !== "object") return { ok: false, error: "请求体应为 JSON 对象" };
  const b = body as Record<string, any>;
  const tiers = b.tiers;
  if (!Array.isArray(tiers)) return { ok: false, error: "tiers 应为数组" };
  if (tiers.length > MAX_TIERS) return { ok: false, error: `tiers 数量过多（最多 ${MAX_TIERS} 个）` };

  let totalImages = 0;
  const out: GenerateTier[] = [];
  for (let i = 0; i < tiers.length; i++) {
    const t = tiers[i];
    if (!t || typeof t !== "object") return { ok: false, error: `tiers[${i}] 不是对象` };

    const label = typeof t.label === "string" ? t.label : "";
    if (label.length > MAX_TEXT_CHARS) return { ok: false, error: `tiers[${i}].label 过长` };

    const images = t.images;
    if (images !== undefined && !Array.isArray(images)) {
      return { ok: false, error: `tiers[${i}].images 应为数组` };
    }
    const ids: string[] = [];
    for (const id of (images ?? []) as unknown[]) {
      if (typeof id !== "string" || !id || id.length > 64) {
        return { ok: false, error: `tiers[${i}].images 含非法 id` };
      }
      if (!getSong(id)) return { ok: false, error: `未知歌曲 id：${id.slice(0, 32)}` };
      ids.push(id);
    }
    totalImages += ids.length;
    if (totalImages > MAX_IMAGES) return { ok: false, error: `歌曲数量过多（最多 ${MAX_IMAGES} 首）` };

    let labelImage: string | null = null;
    if (t.labelImage !== undefined && t.labelImage !== null) {
      if (typeof t.labelImage !== "string") return { ok: false, error: `tiers[${i}].labelImage 应为字符串` };
      if (t.labelImage.length > MAX_LABEL_IMAGE_CHARS) {
        return { ok: false, error: `tiers[${i}].labelImage 过大` };
      }
      if (!t.labelImage.startsWith("data:image/")) {
        return { ok: false, error: `tiers[${i}].labelImage 需为 data:image/... 形式` };
      }
      labelImage = t.labelImage;
    }

    const lvOverrides: Record<string, string> = {};
    if (t.lvOverrides !== undefined && t.lvOverrides !== null) {
      if (typeof t.lvOverrides !== "object" || Array.isArray(t.lvOverrides)) {
        return { ok: false, error: `tiers[${i}].lvOverrides 应为对象` };
      }
      const entries = Object.entries(t.lvOverrides);
      if (entries.length > 1000) return { ok: false, error: `tiers[${i}].lvOverrides 过多` };
      for (const [sid, lv] of entries) {
        if (typeof lv !== "string" || lv.length > MAX_LV_CHARS) {
          return { ok: false, error: `tiers[${i}].lvOverrides 含非法值` };
        }
        if (!getSong(sid)) return { ok: false, error: `lvOverrides 含未知歌曲 id` };
        lvOverrides[sid] = lv;
      }
    }

    out.push({ label, images: ids, labelImage, lvOverrides });
  }

  const title = typeof b.title === "string" ? b.title : "";
  if (title.length > MAX_TEXT_CHARS) return { ok: false, error: "title 过长" };
  const maker = typeof b.maker === "string" ? b.maker : "";
  if (maker.length > MAX_TEXT_CHARS) return { ok: false, error: "maker 过长" };
  const addDescription = b.addDescription === undefined ? true : Boolean(b.addDescription);

  return { ok: true, tiers: out, title, addDescription, maker };
}

const server = Bun.serve({
  port: PORT,
  hostname: HOST,
  async fetch(req) {
    if (req.method === "OPTIONS") {
      return new Response(null, { status: 204, headers: CORS });
    }

    const url = new URL(req.url);
    const path = url.pathname;

    if (req.method === "GET" && path === "/api/health") {
      return json({ ok: true }, 200, { "Cache-Control": "no-store" });
    }

    if (req.method === "GET" && path === "/api/songs") {
      const page = Math.max(1, Number.parseInt(url.searchParams.get("page") ?? "1", 10) || 1);
      const pageSize = Math.max(1, Number.parseInt(url.searchParams.get("pageSize") ?? "50", 10) || 50);
      const total = countSongs();
      const items = listSongsPaged((page - 1) * pageSize, pageSize).map(withThumbBg);
      return json(
        { items, total, page, pageSize, totalPages: Math.ceil(total / pageSize) },
        200,
        { "Cache-Control": CACHE_API },
      );
    }

    // 默认特殊等级列表：只返回 id / name / 图片 URL（不再内嵌 1MB base64）
    // thumb 为 200px 缩略图（弹窗预览、等级标签用）；image 为原图（缩略图缺失时兜底）
    if (req.method === "GET" && path === "/api/special-tiers") {
      const items = listSpecialTiers().map((t) => ({
        id: t.id,
        name: t.name,
        thumb: `/special-thumbs/${encodeURIComponent(t.id)}.webp`,
        image: `/special-tiers/${encodeURIComponent(t.id)}.png`,
      }));
      return json({ items }, 200, { "Cache-Control": CACHE_API });
    }

    const match = path.match(/^\/api\/songs\/(.+)$/);
    if (req.method === "GET" && match) {
      const id = decodeURIComponent(match[1]);
      const song = getSong(id);
      if (!song) return json({ error: "not found" }, 404);
      return json(withThumbBg(song), 200, { "Cache-Control": CACHE_API });
    }

    if (req.method === "GET" && path.startsWith("/thumbs/")) {
      const shortId = path.slice("/thumbs/".length).replace(/\.(webp|png|jpe?g)$/i, "");
      const thumb = getThumb(shortId);
      if (thumb) {
        return new Response(thumb, {
          headers: { "Content-Type": "image/webp", "Cache-Control": CACHE_IMMUTABLE, ...CORS },
        });
      }
      // 没有缩略图（比如还没跑 make_thumbs.py）：回退到原封面，至少图片能显示
      const cover = getCover(shortId);
      if (cover) {
        return new Response(cover, {
          headers: { "Content-Type": "image/png", "Cache-Control": CACHE_IMMUTABLE, ...CORS },
        });
      }
      return new Response("Not found", { status: 404 });
    }

    if (req.method === "GET" && path.startsWith("/covers/")) {
      const shortId = path.slice("/covers/".length).replace(/\.png$/i, "");
      const data = getCover(shortId);
      if (data) {
        return new Response(data, {
          headers: { "Content-Type": "image/png", "Cache-Control": CACHE_IMMUTABLE, ...CORS },
        });
      }
      return new Response("Not found", { status: 404 });
    }

    if (req.method === "GET" && path.startsWith("/special-thumbs/")) {
      const id = decodeURIComponent(path.slice("/special-thumbs/".length)).replace(/\.(webp|png|jpe?g)$/i, "");
      const thumb = getSpecialTierThumb(id);
      if (thumb) {
        return new Response(thumb, {
          headers: { "Content-Type": "image/webp", "Cache-Control": CACHE_IMMUTABLE, ...CORS },
        });
      }
      // 还没生成特殊等级缩略图：回退到原图
      const data = getSpecialTierImage(id);
      if (data) {
        return new Response(data, {
          headers: { "Content-Type": "image/png", "Cache-Control": CACHE_IMMUTABLE, ...CORS },
        });
      }
      return new Response("Not found", { status: 404 });
    }

    if (req.method === "GET" && path.startsWith("/special-tiers/")) {
      const id = decodeURIComponent(path.slice("/special-tiers/".length)).replace(/\.png$/i, "");
      const data = getSpecialTierImage(id);
      if (data) {
        return new Response(data, {
          headers: { "Content-Type": "image/png", "Cache-Control": CACHE_IMMUTABLE, ...CORS },
        });
      }
      return new Response("Not found", { status: 404 });
    }

    if (req.method === "POST" && path === "/api/generate-table") {
      // 1) 按 IP 限流
      const rl = checkRateLimit(clientIp(req));
      if (!rl.ok) {
        return json(
          { error: "请求过于频繁，请稍后再试", retryAfter: rl.retryAfter },
          429,
          { "Retry-After": String(rl.retryAfter), "Cache-Control": "no-store" },
        );
      }

      // 2) 读取请求体（限制大小）
      let buf: ArrayBuffer;
      try {
        const len = Number(req.headers.get("content-length") ?? "");
        if (Number.isFinite(len) && len > MAX_BODY_BYTES) {
          return json({ error: "请求体过大" }, 413);
        }
        buf = await req.arrayBuffer();
      } catch {
        return json({ error: "读取请求体失败" }, 400);
      }
      if (buf.byteLength > MAX_BODY_BYTES) return json({ error: "请求体过大" }, 413);

      let body: unknown;
      try {
        body = JSON.parse(new TextDecoder().decode(buf));
      } catch {
        return json({ error: "请求体不是合法 JSON" }, 400);
      }

      // 3) 参数校验
      const v = validateGenerateBody(body);
      if (!v.ok) return json({ error: v.error }, 400);

      // 4) 并发槽位（满了会排队；排队也满则 429）
      const acquire = genSlots.tryAcquire();
      if (!acquire) {
        return json(
          { error: "当前生成任务较多，请稍后再试" },
          429,
          { "Retry-After": "10", "Cache-Control": "no-store" },
        );
      }
      const release = await acquire;

      const stamp = `${Date.now()}-${Math.random().toString(36).slice(2, 8)}`;
      const inputPath = join(ROOT, "data", `table-in-${stamp}.json`);
      const outputPath = join(ROOT, "data", `table-out-${stamp}.png`);

      try {
        await Bun.write(
          inputPath,
          JSON.stringify({
            tiers: v.tiers,
            title: v.title,
            addDescription: v.addDescription,
            maker: v.maker,
          }),
        );

        // 异步 spawn：不阻塞事件循环（其它接口在生成期间仍可响应）
        const py = findPython();
        const proc = Bun.spawn(
          [py, "generate_table.py", "--input", inputPath, "--output", outputPath],
          { cwd: ROOT, stdout: "ignore", stderr: "pipe" },
        );

        let timedOut = false;
        const timer = setTimeout(() => {
          timedOut = true;
          try {
            proc.kill();
          } catch {
            // 忽略
          }
        }, GEN_TIMEOUT_MS);
        const exitCode = await proc.exited;
        clearTimeout(timer);

        let stderr = "";
        try {
          if (proc.stderr) stderr = await new Response(proc.stderr).text();
        } catch {
          // 忽略
        }

        const outFile = Bun.file(outputPath);
        if (await outFile.exists()) {
          const bytes = await outFile.arrayBuffer();
          return new Response(bytes, {
            headers: { "Content-Type": "image/png", "Cache-Control": "no-store", ...CORS },
          });
        }
        if (timedOut) return json({ error: "生成超时，请稍后再试" }, 504);
        return json(
          { error: "生成失败", detail: (stderr || `exit code ${exitCode}`).slice(-2000) },
          500,
        );
      } catch (err) {
        return json({ error: "生成失败", detail: String(err).slice(0, 500) }, 500);
      } finally {
        Bun.file(inputPath).delete().catch(() => {});
        Bun.file(outputPath).delete().catch(() => {});
        release();
      }
    }

    return json({ error: "not found" }, 404);
  },
});

console.log(`歌曲数据服务已启动：http://${HOST}:${server.port}`);
