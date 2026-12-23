// 歌曲数据只读 API 服务器（Bun + SQLite）

import { countSongs, getCover, getSong, listSongsPaged } from "./db";
import { seedIfEmpty } from "./seed";

seedIfEmpty();

const PORT = Number(process.env.PORT ?? 3001);

const CORS = {
  "Access-Control-Allow-Origin": "*",
  "Access-Control-Allow-Methods": "GET, OPTIONS",
  "Access-Control-Allow-Headers": "Content-Type",
};

function json(data: unknown, status = 200): Response {
  return Response.json(data, {
    status,
    headers: { "Content-Type": "application/json; charset=utf-8", ...CORS },
  });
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

    return json({ error: "not found" }, 404);
  },
});

console.log(`歌曲数据服务已启动：http://localhost:${server.port}`);
