# B站石头扫地机器人评论区售后痛点与避坑研判

> 版本 v1.1 · 成员 B（清洗研判）+ 成员 C（应用展示）交付 · 成员 A 的采集/HBase 交互待补

对指定 B 站石头/Roborock 扫地机器人视频的评论、楼中楼、弹幕做清洗 → 痛点/情感/水军/软广打标 → 风险分与批次演化 → **报告型页面**（风险等级、硬件缺陷清单、可追溯原评论证据链、避坑指南、人工复核后台）。不是数据大屏：全站 0 个图表，不展示播放/互动数字，不存储明文 UID/昵称/城市。

详细背景见 [`doc/`](doc/B站石头扫地机器人评论区售后痛点与避坑研判-项目开发文档%20%281%29.md)。成员 A 归队后从 [`docs/HANDOFF_MEMBER_A.md`](docs/HANDOFF_MEMBER_A.md) 开始。

## 1. 交付了什么

| 模块 | 负责人 | 位置 | 状态 |
|---|---|---|---|
| 清洗/打标/水军/软广/风险分/趋势 | B | [`stone_core/`](stone_core/__init__.py) + [`spark/jobs/`](spark/jobs/job1_clean.py) | 完成，PySpark 3.5.10 实跑两批次四作业通过 |
| Spark 作业 1~4 + run report + HBase Put 计划 | B | [`spark/README.md`](spark/README.md) | 完成；A 加载计划即落库 |
| pain_dict 词表 v1.1 | B | [`config/pain_dict.txt`](config/pain_dict.txt) | 完成（12 code、权重档、关键词） |
| 200 条评估集/调优报告 | B | [`evaluation/`](evaluation/README.md) | 合成银标 + 评估脚本 + 调优报告；**真实 200 条人工标注仍待三人完成** |
| 7 个 REST 接口 + 统一脱敏 | C | [`backend/`](backend/app/main.py) + [`docs/API.md`](docs/API.md) | 完成（demo/JSON fixture 模式）；HBase 适配器待 A |
| P1 研判页 / P2 机型对比 / P3 避坑指南 / P4 后台 | C | [`frontend/`](frontend/index.html) | 完成，Vue3 免构建，浏览器自检通过 |
| 部署 + 合规自检 | C | [`deploy/`](deploy/docker-compose.yml) + [`scripts/compliance_check.py`](scripts/compliance_check.py) | compose/Dockerfile 已交付；本机 Docker daemon 未起，容器未实跑 |
| HBase 建表/落库/读取、真实采集、触发消费 | A | [`docs/HANDOFF_MEMBER_A.md`](docs/HANDOFF_MEMBER_A.md) | 已交付：采集 [`crawler/`](crawler/) + HBase 仓储 [`hbase_repo.py`](backend/app/repositories/hbase_repo.py) + 建表 [`hbase/`](hbase/) + SDK [`hbase-sdk/`](hbase-sdk/) |

**没有 A 也能完整演示**：默认模式读取 [`backend/fixtures/demo_db.json`](backend/fixtures/demo_db.json)（由虚构样例经同一套规则生成）。等 A 的真实样例/HBase 到位后不用改页面/服务层。

## 2. 快速开始

前置：Python 3.11+（本机开发验证 3.14.2；Docker 用 3.12）。前端已 vendored Vue3，无需 Node。

```powershell
python -m pip install -r backend/requirements-dev.txt

# 1) 直接启动 demo（fixture 已随仓库提供）
python -m uvicorn backend.app.main:app --host 127.0.0.1 --port 8000
# 打开 http://127.0.0.1:8000/
```

演示路径建议：
- `/` 报告列表 → `/report/BV1V20DEMO03`（已发布、中危 45、有趋势、有证据链/追评）
- `/report/BV1P10DEMO01` 初始看旧批次（低危 41），最新批次 20260112 为待复核；到 `/admin?tab=reports` 点「复核通过并发布」后刷新该报告应变成 **高危 72**（验证“组长复核后才发布”）
- `/machines`、`/guide`、`/admin?tab=queue`（复核队列 84 条待处理：低置信度 / 疑似水军 / 疑似软广）

可选：想保留后台操作，设置 `STONE_STATE_FILE=D:\stone_runtime\state.json`（仓库外路径）；不设置则每次重启回到 fixture 初始态。重置状态删该文件即可。管理接口无鉴权，仅演示/内网。

### 2.1 开启浏览器端到端自检（可选）

我们开发时用外部 Playwright + 系统 Chrome 做过 UI 自检（截图/交互脚本在工作区外，未入库）。仓库层面的必跑检查：

```powershell
python -m pytest                                           # 规则内核 + 后端 API 集成测试
python scripts/compliance_check.py --write-report           # C4 合规自检，写 docs/COMPLIANCE_REPORT.md
python evaluation/evaluate.py --write-report                # 合成基准，写 evaluation/TUNING_REPORT.md
```

后端集成测试覆盖：7 个正式接口、证据分页/脱敏、机型聚合、指南、复核采纳/改判/删除与即时重算、发布/撤回、种子/机型/触发、JSON 状态持久化、SPA fallback、HBase 未实现时 503 降级、全接口出口无敏感字段/完整 mid_hash。

### 2.2 重新生成 demo（改了词表/规则后）

```powershell
python scripts/build_sample_data.py --out sample_data/raw        # 确定性合成虚构 raw
python spark/src/stone_spark/local_pipeline.py `
  --raw-root sample_data/raw --output-root build/demo `
  --fixture backend/fixtures/demo_db.json `
  --pending-latest-bvs "BV1P10DEMO01,BV1G20DEMO02" `
  --now "2026-12-22T12:00:00+08:00"
```

`--pending-latest-bvs` 用于模拟组长尚未发布的最新批次；不传则全部默认可发布。

## 3. 成员 B：清洗研判（Spark）

完整说明：[`spark/README.md`](spark/README.md)。四作业：

```
job1_clean  raw JSONL → ODS Parquet + t_comment.cf_b 计划 + run report
job2_label  ODS → 水军/软广/痛点/情感/证据 → labeled + cf_a / t_pain_index / t_review_queue / t_dm.cf_a 计划
job3_risk   labeled（当前+上一批）→ risk_score / credibility / top_defects / conclusion / factors + t_agg 计划
job4_diff   两批 labeled → added/removed、trend → 只更新 t_agg.trend 计划
```

- 已验证环境：**PySpark 3.5.10 + Python 3.12 + Java 17**（Windows `local[1]`；PySpark 4.0.1 在本机 Windows Python worker 不稳定，勿用）。命令/解释见 `spark/README.md`。
- 输出均为 `{table,row_key,cells}` JSONL 写入计划，A 的加载器按 [`docs/HANDOFF_MEMBER_A.md`](docs/HANDOFF_MEMBER_A.md) 落 HBase；也可直接 `spark-submit` 后 Put。
- 实跑校验：两个 demo 批次 × 4 作业全部成功；`risk_score/risk_level/credibility/factors/top_defects/trend` 与本地参考管线逐项一致。
- 主要规则/阈值、HBase RowKey 公式（含 MD5 salt 对拍向量）、列族明细都写进了交接文档与 `spark/README.md`。

## 4. 成员 C：后端 + 页面

- 后端 FastAPI 入口 [`backend/app/main.py`](backend/app/main.py)；服务层 [`services.py`](backend/app/services.py)；仓储 [`repositories/`](backend/app/repositories/__init__.py)；脱敏 [`masking.py`](backend/app/masking.py)。
- 7 个正式接口速查 [`docs/API.md`](docs/API.md)；OpenAPI `/docs`。
- 前端：[`frontend/index.html`](frontend/index.html) + [`frontend/assets/`](frontend/assets/app.js)。无构建：vendored `vue.global.prod.js`（MIT，许可证在 `frontend/vendor/VUE_LICENSE.txt`）；手写 history 路由，零图表依赖、零 CDN。
- P1：风险等级徽章 + 一句话结论 + 信用度/样本不足提示 + 固定 AI 声明 + 硬件缺陷卡片（严重度、提及/占比、典型摘录）+ 点击展开证据链（脱敏用户、日期、全文 span 高亮、楼中楼折叠“追评 N 条”、cursor 加载更多）+ 时间演化文字行。
- P2：机型表格（机型｜研判视频数｜风险分｜TOP3 痛点｜售后摘要）；P3：按 pain_code 的购买前验证/售后注意/证据来自哪些视频；P4：复核队列（采纳/改判/删除）、结论发布/撤回、种子 BV 管理、机型映射、批次触发（入队待 A 消费）。
- 部署：[`docs/DEPLOYMENT.md`](docs/DEPLOYMENT.md)、[`backend/Dockerfile`](backend/Dockerfile)、[`deploy/docker-compose.yml`](deploy/docker-compose.yml)。Docker daemon 在本机未运行，未实际构建镜像（compose/Dockerfile 已静态检查）。
- 合规：[`docs/COMPLIANCE_REPORT.md`](docs/COMPLIANCE_REPORT.md) + `scripts/compliance_check.py`（当前通过）。

## 5. 目录结构

```
config/                 pain_dict.txt（共享词表 v1.1）、guide.json、machine_map.sample.json、seed_bv.sample.csv
stone_core/             B/C 共用纯规则内核（文本/词表/情感/标签/软广/水军/风险/RowKey/Put 计划）
spark/                  B 的 4 个 Spark job、公共模块、本地参考管线、README
sample_data/            合成虚构 raw（comment/danmaku/bv_meta 两批），不是真实数据
crawler/                成员A：真实采集（wbi/评论/楼中楼/弹幕 → raw JSONL，脱敏/频控/风控）
hbase/                  成员A：建表 + 预分区（create_tables.hbase）
hbase-sdk/              成员A：Java hbase-sdk（RowKey/salt 与 stone_core 对齐 + 压测 BenchWrite）
backend/app/            C：FastAPI、服务、脱敏、仓储接口/JsonRepository/HbaseRepository 骨架
backend/fixtures/       demo_db.json（由 local_pipeline 生成的后端快照）
backend/tests/          API 集成测试
frontend/               C：Vue3 免构建页面 + vendored Vue
scripts/                build_sample_data/build_eval_set/compliance_check
evaluation/             合成 200 评估集、工作表、指南、评估脚本、调优报告
tests/core/             B 规则单测
tests/crawler/          成员A：wbi/弹幕/schema 采集自测
tests/hbase_repo/       成员A：HbaseRepository（内存客户端）单测
doc/                    组长原始项目开发文档 v1.1（未改）
docs/                   交接/契约/API/部署/合规报告
deploy/                 docker-compose + env 示例
```

> 工具（venv、PySpark、JDK/Hadoop winutils、Playwright、构建产物、截图、Spark 输出）都放在仓库外；`.gitignore` 已排除缓存/运行时目录，避免影响 git 提交。`sample_data/raw`、`backend/fixtures/demo_db.json` 是合成/演示数据，已脱敏（仅哈希，无真实用户）。

## 6. 风险、局限与未完成事项（诚实清单）

- **A 的依赖未完成**：真实采集 raw、seed_bv 正式白名单维护、HBase 表/HbaseRepository/落库、触发 worker、压测。当前 hbase 模式所有接口 503；详见交接文档清单。
- **B4 人工评估未完成**：`evaluation/annotation_set_200.jsonl` 是合成模板银标（human_reviewed=false）；200 条真实人工标注仍需三人按 `evaluation/ANNOTATION_GUIDE.md` 完成，不能用合成 100% 代替真实 ≥85%/≥90% 验收。
- **Docker 未实跑**：本机 daemon 未启动，镜像未构建；需在有 Docker 的环境跑一次 compose up --build。
- **guide 内容为示例（demo）**：`config/guide.json` 的避坑文案是组内示例，状态 `published` 仅用于演示；正式发布前须组长逐条审核。`fixture` 的发布状态是 demo 预置模拟，不是组长真实审批。
- **规则 v1 局限**：OTHER 无种子关键词，规则无法自动产生；情感/否定/软广为可解释启发式，真实泛化待人工评估；水军 simhash 阈值按文档设计，precision 需真实 badcase 验证。
- **管理接口无鉴权**：v1 文档未要求；生产务必反向代理/内网隔离（见部署文档）。
- **契约有几处原文档笔误/未定义项**：salt hash 算法、DDL 的 SPLITS 语法、t_pain_index/t_review_queue 的 SPLITS 不适配 salt、若干额外字段/接口。全部列在 [`docs/CONTRACT_IMPLEMENTATION.md`](docs/CONTRACT_IMPLEMENTATION.md) 与交接文档 §9，需组长群同步后回写主文档。

## 7. 文档索引

- 成员 A 详细施工图：[`docs/HANDOFF_MEMBER_A.md`](docs/HANDOFF_MEMBER_A.md)
- 契约实现与待回写：[`docs/CONTRACT_IMPLEMENTATION.md`](docs/CONTRACT_IMPLEMENTATION.md)
- API：[`docs/API.md`](docs/API.md) · 部署：[`docs/DEPLOYMENT.md`](docs/DEPLOYMENT.md) · 合规报告：[`docs/COMPLIANCE_REPORT.md`](docs/COMPLIANCE_REPORT.md)
- B 算法与 Spark：[`spark/README.md`](spark/README.md)
- 评估：[`evaluation/README.md`](evaluation/README.md) · 标注指南：[`evaluation/ANNOTATION_GUIDE.md`](evaluation/ANNOTATION_GUIDE.md) · 调优报告：[`evaluation/TUNING_REPORT.md`](evaluation/TUNING_REPORT.md)
- 合成样例说明：[`sample_data/README.md`](sample_data/README.md)
