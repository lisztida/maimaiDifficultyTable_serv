# assets/（运行期资源，不提交进 git）

后端生成难度表时会读取这里的资源。这些是数据 / 字体文件，`.gitignore` 已忽略
（只保留本 README）。没有这些文件时，程序会回退到旧路径（`../../servPlan/`）或系统字体。

## 需要放的文件

| 文件 | 说明 |
| --- | --- |
| `bg1.png` | 难度表背景图（建议 2560×2880）——可从工作区根 `servPlan/bg1.png` 复制 |
| `fonts/华康勘亭流W9(P).TTF` | 标题 / 说明字体（华康勘亭流 W9）——**请确认商用授权** |
| `fonts/华康POP2体W9-GB.ttc` | 数字字体（华康 POP2 体 W9）——**请确认商用授权** |
| `fonts/…` | 也可以放免费可商用字体（如 Noto Sans CJK / 思源黑体）并在 `generate_table.py` 的候选表里调整 |

## 查找顺序

- 背景图：环境变量 `TABLE_BG` → `assets/bg1.png` → `../../servPlan/bg1.png`
- 字体：环境变量 `FONTS_DIR` → `assets/fonts/` → Windows 字体目录（`C:\Windows\Fonts` 等）
  → `/usr/share/fonts`、`~/.fonts` 等系统字体目录（Noto CJK / 文泉驿 / 思源黑体 / DejaVu 等）
- 若华康字体缺失：自动回退到系统可用字体（微软雅黑 / Noto Sans CJK 等），程序仍可正常出图。

## 环境变量

| 变量 | 说明 |
| --- | --- |
| `MAIMAI_DB` | 覆盖数据库路径（默认 `data/songs.db`） |
| `TABLE_BG` | 覆盖背景图路径 |
| `FONTS_DIR` | 额外的字体目录（优先于其它目录） |

## git 说明

`.gitignore` 忽略了 `assets/` 下除本 README 外的所有文件（图片与字体属于数据 / 资源文件，不提交）。
