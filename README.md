# maimai-difficulty-serv

难度表工具的后端：Bun + SQLite（单文件数据库），为前端提供歌曲 / 封面 / 默认特殊等级数据，并负责生成难度表图片。

> **数据文件不进 git**：`data/`（`songs.db` 等）、`resource/`、`servPlan/` 都不会提交到仓库。
> 克隆仓库后，请按下面「准备数据 / 运行解析脚本」的说明，用脚本在本地重新生成数据库。

## 目录结构

```text
code/serv/
├── server.ts           # HTTP 服务（默认端口 3001）
├── db.ts               # SQLite 查询封装
├── schema.sql          # 表结构：songs / covers / special_tiers
├── import.py           # ★ 数据解析脚本：resource 版本包 + servPlan 图片 → data/songs.db
├── generate_table.py   # ★ 难度表图片生成脚本（/api/generate-table 调用，也可单独运行）
├── seed.ts / seed.sql  # 测试数据（仅当数据库为空时 bun run seed 才填充）
├── package.json
└── data/songs.db       # 生成的数据文件（.gitignore 已忽略，约 190MB）
```

## 环境要求

- [Bun](https://bun.sh/)（在 Bun 1.4.2 上验证）
- Python 3：
  - `import.py` 只用标准库（`sqlite3`、`zipfile` 等），无需额外安装；
  - `generate_table.py` 需要 **Pillow**：`pip install Pillow`；
  - `bun run import` 调用的是 PATH 上的 `python`，也可以直接 `python import.py`。
- 字体：需要 Windows 的微软雅黑 / Arial；若安装了 **华康勘亭流 W9**、**华康 POP2 体 W9**（位于 `%LOCALAPPDATA%\Microsoft\Windows\Fonts`）会优先使用，缺失时自动回退。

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

脚本依赖 `../../servPlan/bg1.png`、`data/songs.db` 以及本机的 Windows 字体。

## API

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| GET | `/api/health` | 健康检查 |
| GET | `/api/songs?page=&pageSize=` | 分页返回歌曲 |
| GET | `/api/songs/:id` | 单条歌曲 |
| GET | `/api/special-tiers` | 默认特殊等级列表（`id`、`name`、`image` data URL） |
| GET | `/covers/:shortId.png` | 歌曲封面图 |
| GET | `/special-tiers/:id.png` | 默认特殊等级图片 |
| POST | `/api/generate-table` | 生成难度表图片（body 含 `tiers`、`title`、`addDescription`、`maker`），返回 PNG |

## 不进 git 的文件

`.gitignore` 已忽略：`data/`、`*.db`、`*.db-journal`、`*.db-wal`、`*.db-shm`、`__pycache__/`、`*.pyc`。
`resource/` 与 `servPlan/` 位于工作区根目录（仓库之外），同样不会被提交。
测试数据 `seed.sql` 保留在仓库中，供 `bun run seed` 使用。
