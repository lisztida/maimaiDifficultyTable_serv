# maimai-difficulty-serv

难度表工具的后端：Bun + SQLite（单文件数据库），为前端提供歌曲 / 封面 / 默认特殊等级数据，并负责生成难度表图片。

> **数据文件不进 git**：`data/`（`songs.db` 等）、`resource/`、`servPlan/` 都不会提交到仓库。
> 克隆仓库后，请按下面「准备数据 / 运行解析脚本」的说明，用脚本在本地重新生成数据库。

## 目录结构

```text
code/serv/
├── server.ts           # HTTP 服务（默认端口 3001）
├── db.ts               # SQLite 查询封装
├── schema.sql          # 表结构：songs / covers / special_tiers / thumbs
├── import.py           # ★ 数据解析脚本：resource 版本包 + servPlan 图片 → data/songs.db
├── make_thumbs.py      # ★ 封面缩略图（thumbs 表，WebP 200×200）；import.py 会自动调用
├── generate_table.py   # ★ 难度表图片生成脚本（/api/generate-table 调用，也可单独运行）
├── seed.ts / seed.sql  # 测试数据（仅当数据库为空时 bun run seed 才填充）
├── assets/             # 运行期资源（bg1.png、字体）：不进 git，见 assets/README.md
├── package.json
└── data/songs.db       # 生成的数据文件（.gitignore 已忽略，约 190MB）
```

## 环境要求

- [Bun](https://bun.sh/)（在 Bun 1.4.2 上验证）
- Python 3：
  - `import.py` 只用标准库（`sqlite3`、`zipfile` 等），无需额外安装；
  - `generate_table.py` 与 `make_thumbs.py` 需要 **Pillow**：`pip install Pillow`；
  - `bun run import` 调用的是 PATH 上的 `python`，也可以直接 `python import.py`。
- 字体：需要 Windows 的微软雅黑 / Arial；若安装了 **华康勘亭流 W9**、**华康 POP2 体 W9**（位于 `%LOCALAPPDATA%\Microsoft\Windows\Fonts`）会优先使用，缺失时自动回退。
  生产（Linux）环境可以把字体放进 `assets/fonts/`（或设 `FONTS_DIR`），查找顺序见 `assets/README.md`；
  没有华康字体时会自动回退到系统字体（Noto Sans CJK / 文泉驿等）。

## 准备数据并运行解析脚本

仓库里不包含任何数据文件。运行前请在工作区根目录（即 `code/serv` 的上两级）准备：

```text
maimaiDifficultyTable/
├── resource/                 # maimai 版本包（*.zip，共 28 个）
│   └── 01 maimai.zip …       # 文件名形如 "<序号> <版本名>.zip"
│                             # zip 内需包含 */maidata.txt 与 */bg.png
└── servPlan/
    ├── bg1.png               # 难度表背景图（建议 2560×2880）
    ├── 葱.png                 # 默认特殊等级图片（6 张）
    ├── 逢板茜大头.png
    ├── 盒子.png
    ├── 龙头.png
    ├── 魔鬼头.png
    └── 圣诞树.png
```

然后在 `code/serv` 下运行解析脚本：

```powershell
cd code\serv
python import.py        # 或： bun run import
```

脚本会做这些事（输出到 `data/songs.db`）：

1. 遍历 `resource/*.zip`，读取每个谱面的 `maidata.txt`；
2. 只保留定数 **≥ 14** 的谱面，并把定数归一化为小数（`14` → 14.0，`14+` → 14.7）；
3. 解析出：id=`<shortId>_5`（Master）/`<shortId>_6`（Re:Master）、type（DX / Standard，标题带 `[SD]` 的记为 Standard 并去掉标记）等；
4. 把每首歌的封面 `bg.png` 以 BLOB 存入 `covers` 表；
5. 把 `servPlan/` 里的 6 张默认特殊等级图片写入 `special_tiers` 表（`葱`→cong、`逢板茜大头`→fengbanxi、`盒子`→hezi、`龙头`→longtou、`魔鬼头`→moguitou、`圣诞树`→shengdanshu）；
6. 生成/更新 `data/songs.db`（该文件不会进入 git）。

导入完成后启动服务：

```powershell
bun run start    # 或 bun run dev（改动文件自动重启）
```

> 可选：数据库为空时 `bun run seed` 会用 `seed.sql` 写入一小份测试数据（测试用，真实数据请跑 `import.py`）。

## generate_table.py 的用法

正常情况下由前端「生成难度表」→ `POST /api/generate-table` → `server.ts` 自动调用它，不需要手动运行。
也可以单独运行来调试排版：

```powershell
python generate_table.py --input tiers.json --output table.png
```

输入 JSON 示例（字段与前端生成请求一致）：

```json
{
  "tiers": [
    { "label": "15",   "images": ["11591_5"], "labelImage": null, "lvOverrides": {} },
    { "label": "1-2",  "images": ["11591_5"], "labelImage": null, "lvOverrides": { "11591_5": "14.5/14.7" } },
    { "label": "",     "images": ["11591_5"], "labelImage": "data:image/png;base64,...", "lvOverrides": {} }
  ],
  "title": "舞萌DX-Lv14曲目相对难度分层表",
  "addDescription": true,
  "maker": "雷人、牢达、DeepSeek"
}
```

- `label`：标准等级写 `15` / `14.9` 形式；个人差写区间（`1-2`、`13+ - 0` 等）；特殊等级 `label` 留空并给 `labelImage`（data URL）。
- `images`：歌曲 id（`shortId_5` = Master，`shortId_6` = Re:Master）。
- `lvOverrides`：手动改过的定数（song id → 文本）。若传入值与数据库不同，则以传入值为准；含 `/` 的定数（如 `14.5/14.7`）后半部分会用补色绘制。
- `addDescription`：是否绘制说明文字；`maker`：制表人（默认「雷人、牢达、DeepSeek」）。

脚本依赖：背景图（`TABLE_BG` → `assets/bg1.png` → `../../servPlan/bg1.png`）、`data/songs.db`、
以及字体（`FONTS_DIR` → `assets/fonts/` → Windows 字体目录 → `/usr/share/fonts` 等）。

## 缩略图（make_thumbs.py）

封面原图较大（317 张共 186MB，平均 602KB），但前端卡片只显示 72~150px。`make_thumbs.py` 会为
`covers` 表里的每张封面生成 **WebP 200×200** 缩略图（平均约 10KB），写入 `thumbs` 表；
同时为 `special_tiers` 的默认特殊等级图片生成缩略图（最大边 200px、保留 alpha 的 WebP），写入 `special_thumbs` 表：

```powershell
cd code\serv
python make_thumbs.py      # 或： bun run thumbs
```

- `import.py` 跑完会自动尝试调用它（有 Pillow 时）；老数据库可单独运行一次；
- `/api/songs`、`/api/songs/:id` 返回的 `bg` 指向 `/thumbs/<shortId>.webp`；
- `/thumbs/*` 没有对应缩略图时会自动回退到原封面（`/covers/*`），不会 404；
- `/covers/:shortId.png` 仍保留原图（如以后需要大图）；`generate_table.py` 用原图不受影响；
- 317 张 → 186MB 降到约 3MB；标准卡片每页 120 张 ≈ 1.15MB。
- 特殊等级：6 张原图 792KB → 缩略图 15.5KB（逢板茜大头 787KB → 9KB）；`/api/special-tiers` 只返回
  `id`/`name`/`thumb`/`image` URL（约 650 字节，不再内嵌 base64）；前端只在「打开特殊等级弹窗」
  或「导入含特殊等级的 JSON」时才去取缩略图。

## API

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| GET | `/api/health` | 健康检查 |
| GET | `/api/songs?page=&pageSize=` | 分页返回歌曲 |
| GET | `/api/songs/:id` | 单条歌曲 |
| GET | `/api/special-tiers` | 默认特殊等级列表（`id`、`name`、`thumb` 缩略图 URL、`image` 原图 URL） |
| GET | `/covers/:shortId.png` | 歌曲封面图 |
| GET | `/thumbs/:shortId.webp` | 歌曲封面缩略图（WebP 200×200；`/api/songs` 返回的 `bg` 就指向它） |
| GET | `/special-tiers/:id.png` | 默认特殊等级图片 |
| GET | `/special-thumbs/:id.webp` | 默认特殊等级缩略图（WebP 最大边 200px，保留 alpha） |
| POST | `/api/generate-table` | 生成难度表图片（body 含 `tiers`、`title`、`addDescription`、`maker`），返回 PNG |

## 环境变量（生产部署 / 调参用）

| 变量 | 默认值 | 说明 |
| --- | --- | --- |
| `PORT` | `3001` | 监听端口 |
| `HOST` | `127.0.0.1` | 监听地址（生产默认只监听本机，由 Caddy 反代对外；本地想直连可设 `0.0.0.0`） |
| `ALLOWED_ORIGIN` | （空） | 同域部署不需要 CORS；要给别的域名跨域访问时才设置为前端域名 |
| `PYTHON` | 自动探测 | 指定 Python 可执行文件（默认 Windows 试 `python`，Linux 试 `python3`） |
| `MAIMAI_DB` | `data/songs.db` | 数据库路径 |
| `TABLE_BG` | `assets/bg1.png` → `../../servPlan/bg1.png` | 背景图路径 |
| `FONTS_DIR` | — | 额外字体目录（优先查找） |
| `GEN_MAX_CONCURRENT` | `1` | 同时进行的生成任务数 |
| `GEN_QUEUE_MAX` | `8` | 生成排队上限（超过直接 429） |
| `GEN_TIMEOUT_MS` | `45000` | 单次生成超时（毫秒） |
| `GEN_RATE_LIMIT` / `GEN_RATE_WINDOW_MS` | `5` / `60000` | 每个 IP 在窗口内可发起的生成请求数 |
| `MAX_BODY_BYTES` | `4194304` | 生成请求体上限（4MB） |
| `MAX_TIERS` / `MAX_IMAGES` | `60` / `600` | 单次生成的等级数 / 歌曲总数上限 |
| `MAX_LABEL_IMAGE_CHARS` | `2097152` | 特殊等级 `labelImage` data URL 的长度上限 |

> 生产部署（systemd + Caddy + Cloudflare）见 `onlinePlan/onlinePlan.md`。

## `/api/generate-table` 的限制与防护

- 请求体 ≤ 4MB；`tiers` ≤ 60 个、歌曲总数 ≤ 600；`images` 必须是存在的 song id；
  `labelImage` 必须是 `data:image/...` 且长度 ≤ 2M 字符；`lvOverrides` 值 ≤ 16 字符；
- 按 IP 限流（默认 5 次/分钟）→ 超限返回 `429` + `Retry-After`；
- 全局并发上限（默认 1），超出排队（最多 8 个），排队满返回 `429`；
- 异步 `Bun.spawn` 调用 `generate_table.py`，单次超时 45s → `504`；**不会阻塞其它接口**；
- 错误信息只返回简短 `error` / 截断的 stderr；
- 只读接口带缓存头：`/covers/*`、`/thumbs/*`、`/special-tiers/*`、`/special-thumbs/*` 为 `public, max-age=2592000, immutable`，
`/api/songs`、`/api/special-tiers` 为 `public, max-age=300`，生成结果 `no-store`。

## 不进 git 的文件

`.gitignore` 已忽略：`data/`、`*.db`、`*.db-journal`、`*.db-wal`、`*.db-shm`、`__pycache__/`、`*.pyc`，
以及 `assets/` 下除 `assets/README.md` 之外的文件（背景图 / 字体）。
`resource/` 与 `servPlan/` 位于工作区根目录（仓库之外），同样不会被提交。
测试数据 `seed.sql` 保留在仓库中，供 `bun run seed` 使用。
