# 成员A · HBase 建表与落库

- `create_tables.hbase`：A-2 建表 + 预分区（修正文档 5.5 笔误，见 `docs/HANDOFF_MEMBER_A.md` §5.1）。
- 写入通道：
  - 首批全量：建议 HFile bulkload（文档 5.6），或直接用 `scripts/load_hbase_plans.py` 批量 Put；
  - 日常增量：`scripts/load_hbase_plans.py` 批量 Put（500~1000 条/flush）。

## 执行

```bash
hbase shell hbase/create_tables.hbase
```

## 加载 B 的 Put 计划（A-3）

```bash
python scripts/load_hbase_plans.py --batch 20260105 --plans-root spark/output
```

环境变量：`STONE_HBASE_THRIFT_HOST`（默认 localhost）、`STONE_HBASE_THRIFT_PORT`（默认 9090）。

## 压测（A-3）

见 `hbase-sdk/`（Java BenchWrite）或 `docs/HANDOFF_MEMBER_A.md` §8.2 的验收清单。
