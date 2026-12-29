// 歌曲数据只读 API 服务器（Bun + SQLite）+ 难度表生成

import { existsSync, readdirSync } from "node:fs";
import { join } from "node:path";
import { countSongs, getCover, getSong, getSpecialTierImage, listSongsPaged, listSpecialTiers } from "./db";
import { seedIfEmpty } from "./seed";

seedIfEmpty();

const ROOT = import.meta.dir;
const PORT = Number(process.env.PORT ?? 3001);

const CORS = {
  "Access-Control-Allow-Origin": "*",
  "Access-Control-Allow-Methods": "GET, POST, OPTIONS",
  "Access-Control-Allow-Headers": "Content-Type",
};

function json(data: unknown, status = 200): Response {
  return Response.json(data, {
    status,
    headers: { "Content-Type": "application/json; charset=utf-8", ...CORS },
  });
}

// 找一个带 Pillow 的 Python（优先 PATH，其次 DSH 内置运行时）
function findPython(): string {
  const candidates: string[] = ["python"];
  const home = process.env.USERPROFILE ?? process.env.HOME ?? "";
  const runtimes = join(home, ".dsh", "dsh-runtimes");
  try {
    if (existsSync(runtimes)) {
      for (const dir of readdirSync(runtimes)) {
        const p = join(runtimes, dir, "dependencies", "python", "python.exe");
        if (existsSync(p)) candidates.push(p);
      }
    }
  } catch {
    // 忽略发现失败
  }
  for (const c of candidates) {
    try {
      const check = Bun.spawnSync([c, "-c", "import PIL"], { stdout: "ignore", stderr: "ignore" });
      if (check.exitCode === 0) return c;
    } catch {
      // 继续尝试下一个
    }
  }
  return "python";
}

const server = Bun.serve({
  port: PORT,
  async fetch(req) {
    if (req.method === "OPTIONS") {
      return new Response(null, { status: 204, headers: CORS });
    }

    const url = new URL(req.url);
    const path = url.pathname;

    if (req.method === "GET" && path === "/api/health") {
      return json({ ok: true });
    }

    if (req.method === "GET" && path === "/api/songs") {
      const page = Math.max(1, Number.parseInt(url.searchParams.get("page") ?? "1", 10) || 1);
      const pageSize = Math.max(1, Number.parseInt(url.searchParams.get("pageSize") ?? "50", 10) || 50);
      const total = countSongs();
      const items = listSongsPaged((page - 1) * pageSize, pageSize);
      return json({ items, total, page, pageSize, totalPages: Math.ceil(total / pageSize) });
    }

    // 默认特殊等级列表（名称 + 图片 data URL）
    if (req.method === "GET" && path === "/api/special-tiers") {
      const items = listSpecialTiers().map((t) => {
        const data = getSpecialTierImage(t.id);
        return {
          id: t.id,
          name: t.name,
          image: data ? `data:image/png;base64,${Buffer.from(data).toString("base64")}` : null,
        };
      });
      return json({ items });
    }

    const match = path.match(/^\/api\/songs\/(.+)$/);
    if (req.method === "GET" && match) {
      const id = decodeURIComponent(match[1]);
      const song = getSong(id);
      if (!song) return json({ error: "not found" }, 404);
      return json(song);
    }

    if (req.method === "GET" && path.startsWith("/covers/")) {
      const shortId = path.slice("/covers/".length).replace(/\.png$/i, "");
      const data = getCover(shortId);
      if (data) {
        return new Response(data, { headers: { "Content-Type": "image/png", ...CORS } });
      }
      return new Response("Not found", { status: 404 });
    }

    if (req.method === "GET" && path.startsWith("/special-tiers/")) {
      const id = decodeURIComponent(path.slice("/special-tiers/".length)).replace(/\.png$/i, "");
      const data = getSpecialTierImage(id);
      if (data) {
        return new Response(data, { headers: { "Content-Type": "image/png", ...CORS } });
      }
      return new Response("Not found", { status: 404 });
    }

    if (req.method === "POST" && path === "/api/generate-table") {
      try {
        const body = await req.json();
        const tiers = body?.tiers;
        if (!Array.isArray(tiers)) return json({ error: "invalid body：tiers 应为数组" }, 400);

        const stamp = `${Date.now()}-${Math.random().toString(36).slice(2, 8)}`;
        const inputPath = join(ROOT, "data", `table-in-${stamp}.json`);
        const outputPath = join(ROOT, "data", `table-out-${stamp}.png`);

        await Bun.write(
          inputPath,
          JSON.stringify({
            tiers,
            title: body?.title ?? "",
            addDescription: body?.addDescription ?? true,
            maker: body?.maker ?? "",
          }),
        );

        const py = findPython();
        const proc = Bun.spawnSync(
          [py, "generate_table.py", "--input", inputPath, "--output", outputPath],
          { cwd: ROOT, stdout: "pipe", stderr: "pipe" },
        );

        const outFile = Bun.file(outputPath);
        if (await outFile.exists()) {
          const bytes = await outFile.arrayBuffer();
          Bun.file(inputPath).delete().catch(() => {});
          outFile.delete().catch(() => {});
          return new Response(bytes, { headers: { "Content-Type": "image/png", ...CORS } });
        }

        Bun.file(inputPath).delete().catch(() => {});
        const detail = new TextDecoder().decode(proc.stderr ?? new Uint8Array());
        return json({ error: "生成失败", detail }, 500);
      } catch (err) {
        return json({ error: "生成失败", detail: String(err) }, 500);
      }
    }

    return json({ error: "not found" }, 404);
  },
});

console.log(`歌曲数据服务已启动：http://localhost:${server.port}`);
