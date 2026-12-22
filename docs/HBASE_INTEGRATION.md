# 成员A · HBase 集成说明（A-1 ~ A-5 交付）

> 施工图见 [`HANDOFF_MEMBER_A.md`](HANDOFF_MEMBER_A.md)。本文只讲「怎么跑 A 交付的东西」。

## 交付物速览

| 编号 | 内容 | 位置 |
|---|---|---|
| A-1 | 真实采集（wbi/评论/楼中楼/弹幕 → raw JSONL） | [`crawler/`](../crawler/) |
| A-2 | 建表 + 预分区（修正文档 5.5 笔误） | [`hbase/create_tables.hbase`](../hbase/create_tables.hbase) |
| A-3 | B 的 Put 计划落库加载器 | [`scripts/load_hbase_plans.py`](../scripts/load_hbase_plans.py) |
| A-4 | HBase 仓储适配器（后端 21 方法） | [`backend/app/repositories/hbase_repo.py`](../backend/app/repositories/hbase_repo.py) |
| A-4(bridge) | Java hbase-sdk 六方法（RowKey/salt 与 stone_core 对齐） | [`hbase-sdk/`](../hbase-sdk/) |
| A-5 | 批次触发消费 worker（骨架） | [`scripts/trigger_worker.py`](../scripts/trigger_worker.py) |

## 切换 hbase 模式

```bash
pip install -r backend/requirements-hbase.txt        # happybase（Thrift）
export STONE_DATA_MODE=hbase
export STONE_HBASE_THRIFT_HOST=localhost STONE_HBASE_THRIFT_PORT=9090
export STONE_STATE_FILE=/var/lib/stone/admin_state.json   # 管理扩展数据持久化（可选但生产必设）
python -m uvicorn backend.app.main:app --port 8000
```

`/api/v1/health` 返回 `status:"ok"` + `repository.mode:"hbase"` 即为连通；
未装 happybase / 连不上时 health 为 `degraded`，数据接口 503（不会悄悄连假数据）。

## 落库与联调顺序

1. `hbase shell hbase/create_tables.hbase`（t_comment/t_dm 各 16 region）。
2. 跑 B 的 Spark 四作业生成 `spark/output/hbase_plans/{batch}/...`。
3. `python scripts/load_hbase_plans.py --batch 20260105 --plans-root spark/output`。
   （t_review_queue 自动跳过已处理项；首批全量建议 HFile bulkload。）
4. 验收清单见 `HANDOFF_MEMBER_A.md` §8.2。

## 测试

```bash
python -m pytest tests/crawler tests/hbase_repo -q   # 采集自测 + HbaseRepository 单测（无需集群）
cd hbase-sdk && mvn test                             # RowKey/salt 对拍向量（含交接文档 §1.2）
```

## 红线自检

- 采集端 `mid_hash = SHA256(mid + STONE_MID_SALT)`，明文 mid 不落盘；location 只留省级。
- 无登录态；频控 ≥2s+抖动；风控 10min/1h/停。
- `STONE_MID_SALT` 与组长确认后经环境变量注入，**不提交仓库**。
