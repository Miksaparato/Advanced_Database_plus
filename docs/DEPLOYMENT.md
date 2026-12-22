# 部署与运维说明（成员 C / C4）

## 1. 形态

- 单进程 FastAPI：同时提供 `/api/v1/*` 与已构建好的静态前端 `frontend/`（Vue3 global prod bundle vendored，**无需 Node 构建**）。
- 无数据库依赖的 demo 模式：`STONE_DATA_MODE=json`，读取 `backend/fixtures/demo_db.json`；可选 `STONE_STATE_FILE` 把后台操作持久化为 JSON。
- 接入 HBase 后：`STONE_DATA_MODE=hbase`，由成员 A 实现 `backend/app/repositories/hbase_repo.py`（见交接文档）。
- 全站无图表库、无 canvas 图表，前端只有文字/表格/徽章/时间线列表。

## 2. 本地运行（推荐给 B/C 联调、演示）

```powershell
# 仓库根目录，Python 3.11+（本机开发用 3.14.2；Docker 用 3.12）
python -m pip install -r backend/requirements-dev.txt
python -m uvicorn backend.app.main:app --host 127.0.0.1 --port 8000
```

打开 `http://127.0.0.1:8000/`。默认 `STONE_DATA_MODE=json`、不设 `STONE_STATE_FILE` → **内存状态**，重启后恢复 fixture 初始状态（适合反复演示）。
想保留后台操作：

```powershell
$env:STONE_STATE_FILE = "D:\stone_runtime\state.json"   # 会自动创建/加载；不放仓库
python -m uvicorn backend.app.main:app --host 127.0.0.1 --port 8000
```

重置 demo 状态：停止服务后删除 `STONE_STATE_FILE` 对应文件即可（不要删除仓库里的 `backend/fixtures/demo_db.json` 源 fixture，除非想重新生成）。

重新生成 fixture（改词表/规则/样例后）：

```powershell
python spark/src/stone_spark/local_pipeline.py `
  --raw-root sample_data/raw --output-root build/demo `
  --fixture backend/fixtures/demo_db.json `
  --pending-latest-bvs "BV1P10DEMO01,BV1G20DEMO02" `
  --now "2026-12-22T10:00:00+08:00"
```

## 3. 环境变量（前缀 `STONE_`，见 `backend/app/config.py`）

| 变量 | 默认 | 说明 |
|---|---|---|
| `STONE_DATA_MODE` | `json` | `json` / `hbase`；hbase 需 A 实现后可用 |
| `STONE_FIXTURE_PATH` | `<root>/backend/fixtures/demo_db.json` | json 模式读取的 fixture |
| `STONE_STATE_FILE` | 空（内存） | json 模式后台操作持久化文件；建议放 `/var/lib/stone/state.json` 之类卷挂载路径 |
| `STONE_CONFIG_DIR` | `<root>/config` | pain_dict/guide 的位置（后端仅 guide 由仓储给出；B 的 Spark 作业也用它） |
| `STONE_CORS_ORIGINS` | 空 | 逗号分隔跨域来源；同源部署留空。**不要配置 `*`** |
| `STONE_MAX_EVIDENCE_LIMIT` | 50 | 证据分页上限（Settings 字段，环境变量 `STONE_MAX_EVIDENCE_LIMIT`） |
| `STONE_DEFAULT_EVIDENCE_LIMIT` | 10 | 证据默认 limit |
| `STONE_HBASE_*` | - | **待 A 定义**（Thrift/REST/ZK 等），`HbaseRepository.__init__` 读取 |

`.env` 可放在启动工作目录（根目录 / `deploy/` compose 的 env），已被 `.gitignore` 忽略；`deploy/.env.example` 是模板。

## 4. Docker Compose 单机部署

文件：[`backend/Dockerfile`](../backend/Dockerfile)、[`deploy/docker-compose.yml`](../deploy/docker-compose.yml)、[`deploy/.env.example`](../deploy/.env.example)。镜像基于 `python:3.12-slim`，非 root 用户运行；健康检查访问 `/api/v1/health`；数据卷 `stone_state` 挂到 `/var/lib/stone`。

```bash
cd deploy
cp .env.example .env
docker compose up -d --build
docker compose ps
curl http://127.0.0.1:8000/api/v1/health
# 日志/排错：docker compose logs -f stone-api
# 重置演示状态：docker compose down -v  （会删 stone_state 卷）
```

- **本机验证状态**：编写交付时本机 Docker Desktop daemon 未启动，因此**未实际构建/启动容器**；`Dockerfile`/`docker-compose.yml` 语法与 COPY 路径已静态检查。请在有 Docker 的机器上跑一次 `docker compose up --build` 并确认 health=ok、首页可开。
- 镜像只复制 `stone_core/config/backend/frontend`（`.dockerignore` 排除测试/样例/Spark/文档），足够运行 API+页面。
- 若要接 HBase，把 `STONE_DATA_MODE=hbase` 及 `STONE_HBASE_*` 加进 `deploy/.env`/compose environment；HBase/HDFS/Spark 基建不在本 compose 内（文档 7.4：由基建提供）。
- 需要 HTTPS/域名时建议在 Compose 前加 Nginx/Caddy 反向代理终止 TLS；不需要另起静态服务，FastAPI 已托管页面。

## 5. 生产/演示安全边界

- **管理接口无鉴权**（文档 v1 未要求用户体系；演示用）。上线前必须至少满足其一：
  - 只监听内网/本机，不让公网直达；
  - 反向代理对 `/admin`、`/api/v1/admin/*` 加 BasicAuth / OIDC / IP 白名单；前台只暴露公开 GET 与 `/api/v1/health`。
  - 不要为了演示把管理接口暴露到公网。若组长要求内置鉴权，需要作为新契约补做（当前没有）。
- CORS：默认同源关闭；如单独静态域名，配置精确来源白名单，不填 `*`。
- 安全响应头：`X-Content-Type-Options: nosniff`、`Referrer-Policy: strict-origin-when-cross-origin`、`X-Frame-Options: SAMEORIGIN`。无内联脚本，无外部 CDN。
- 证据内容在 Vue 模板里通过文本插值 + `MarkText` 组件输出，**不使用 `v-html`**，原文只读不可改。
- 后端日志不打印请求体（避免把评论内容/潜在标识写日志）；Uvicorn access log 只含路径/查询（pain_code/bv 等非个人信息）。HBase 适配器也不要打印 `mid_hash`。

## 6. 切换 HBase 模式（A 完成后）

1. A 按 [`HANDOFF_MEMBER_A.md`](HANDOFF_MEMBER_A.md) 建表、导入 B 的 Put 计划、实现 `HbaseRepository`。
2. 设置 `STONE_DATA_MODE=hbase` 及 A 的 `STONE_HBASE_*`。
3. `GET /api/v1/health` 应为 `{"status":"ok","data_mode":"hbase","repository":{"ok":true,"mode":"hbase"}}`。
4. 按交接文档 §8 跑接口/合规/压测；管理操作（发布/改判/白名单/机型/触发）需持久化到 A 的生产存储。
5. 若 HBase 未完成，保持 `STONE_DATA_MODE=json` 即可让 B/C 的页面和接口继续演示。

## 7. 故障排查

| 现象 | 检查 |
|---|---|
| `/api/v1/health` 503 或 degraded | 是否 `STONE_DATA_MODE=hbase` 但 A 未实现；是否 fixture 路径不存在（启动会报 FileNotFoundError） |
| 打开页面 404 / 空白 | 确认 `frontend/index.html`、`assets/*.js`、`vendor/vue.global.prod.js` 存在；`/assets/...` 返回 200；浏览器控制台是否 JS 错误 |
| `conf conclusion` 为空/趋势空 | 该批次 `publish_status != published`；在 `/admin` → 结论发布 里发布（或 API publish） |
| 右侧风险分是旧批次 | 新批次 pending，公开 latest 使用上一个 published；发布新批次后刷新 |
| `/machines` 503 提示 factors | t_agg 缺 `g:factors`，请 A 重新导入 job3 计划或按交接文档补列 |
| 改判后前台没变 | 改判会把该批重置 pending；去「结论发布」重新发布 |
| 管理页面显示 queued 永远不动 | 批次触发只入队，需 A 的调度 worker 消费（当前 demo 无 worker） |
| 只显示前 20 条复核项 | 页面有“再显示 20 条”按钮；不是接口缺失 |
| 状态重启后被重置 | 未设置 `STONE_STATE_FILE`（json 模式为内存）；绑定持久卷/文件 |

## 8. 数据/隐私合规

见 [`COMPLIANCE_REPORT.md`](COMPLIANCE_REPORT.md) 与 `scripts/compliance_check.py`。每改前端或接口后运行：

```bash
python scripts/compliance_check.py --write-report
```

要求：源码/响应无完整 mid_hash/明文 mid/昵称/城市；无图表库；7 个 v1 接口存在；报告带固定 AI 声明。HBase 完成后请扩展脚本或人工复核 HBase 模式。
