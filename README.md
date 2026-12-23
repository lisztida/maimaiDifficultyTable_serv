# maimai-difficulty-serv

歌曲数据后端：Bun + SQLite（**单文件数据库**，无需独立配置数据库服务）。前端只读取、不写入。

## 运行

```powershell
cd D:\workplace\maimaiDifficultyTable\code\serv
bun run start    # 启动 API 服务器（默认端口 3001，可用 PORT 覆盖）
bun run import   # 解析 resource/ 下的版本包，更新 songs 表与封面图
bun run seed     # 手动填充测试数据（数据库为空时才会填充）
bun run dev      # 开发模式（文件变化自动重启）
```

## 数据存储

- 数据库文件：`data/songs.db`（SQLite 单文件，首次运行自动创建）
- 表结构：`schema.sql`
- 初始测试数据：`seed.sql`
- 真实数据导入：`import.py`（解析 `resource/*.zip`，写入 songs 表 + 提取封面到 `public/covers/`）

## API（只读）

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| GET | `/api/health` | 健康检查 |
| GET | `/api/songs` | 返回全部歌曲 |
| GET | `/api/songs/:id` | 按 id 返回单条歌曲 |
| GET | `/covers/:shortId.png` | 封面图片 |

响应为 JSON，字段与前端 `Song` 类型一致：`id / shortId / dif / type / title / artist / wholebpm / bg / lv / des / version`。
