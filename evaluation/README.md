# 评估与调优（成员 B4）

## 文件

| 文件 | 说明 |
|---|---|
| [`annotation_set_200.jsonl`](annotation_set_200.jsonl) | 200 条**合成模板银标**开发集：11 个具体痛点 ×13 + OTHER×10 + 正面15 + 中性10 + 否定/疑问硬负例12 + 软广10；`human_reviewed=false` |
| [`annotation_worksheet.csv`](annotation_worksheet.csv) | 人工标注工作表（UTF-8 BOM，空列：annotator / human_sentiment / human_pain_codes / human_is_ad / human_ad_type / notes） |
| [`ANNOTATION_GUIDE.md`](ANNOTATION_GUIDE.md) | 标注口径、边界案例、三人分工与验收方法 |
| [`evaluate.py`](evaluate.py) | 在任意同 schema JSONL 上评估规则 v1，与 keyword-only 基线对比，写 TUNING_REPORT |
| [`TUNING_REPORT.md`](TUNING_REPORT.md) | 最近一次自动生成的指标/分 pain_code 表/错误样本/调优点 |
| [`eval_details.json`](eval_details.json) | 最近一次评估的汇总 + 错误明细（机器可读） |

## 怎么跑

```powershell
# 可选：重新生成合成集（确定性）
python scripts/build_eval_set.py
# 评估并重写 TUNING_REPORT.md / eval_details.json
python evaluation/evaluate.py --write-report
```

## 合成基准结果（当前规则 v1.1）

- 情感准确率 100.0%（200 条合成边界），keyword-only 基线 77.0%
- 痛点整条完全匹配准确率 95.0%；微平均 Precision 100% / Recall 93.5% / F1 0.966；**所有错误都来自 OTHER 无法被规则命中（10 条 FN）**
- 软广 is_ad P/R/F1 = 100% / 100% / 100%（10 条合成软广）；ad_type 全对
- 这些数字只说明规则在模板边界用例上的行为，**不是真实评论泛化指标，也不是 B4 人工验收**。

## B4 人工评估：尚未完成（需三人）

项目文档要求“人工标注 200 条（三人分摊，每人约 70 条；每个 pain_code ≥10 条）：pain 标签准确率 ≥85%，sentiment ≥90%”。当前仓库提供的是：
1. 可运行的规则 v1 与合成开发基准；
2. 人工标注工作表模板 + 标注指南 + 评估脚本。

**仍需完成的人工步骤**：
1. 从真实 ODS（等 A 的真实样例到位后）分层抽样 200 条：每个 pain_code ≥10（含 OTHER），覆盖主评/楼中楼、正面/中性/边界否定/疑问/软广；
2. 拆成 3 份（每人约 70 条），按 [`ANNOTATION_GUIDE.md`](ANNOTATION_GUIDE.md) 独立标注 `human_sentiment / human_pain_codes / human_is_ad`；
3. 组内 adjudicate 分歧，形成最终金标 → 转成与 `annotation_set_200.jsonl` 相同 schema 的人标文件（`gold` 用 adjudicated 值）；
4. `python evaluation/evaluate.py --dataset <人标文件> --out-dir evaluation --write-report` 生成**正式** TUNING_REPORT（脚本会写原路径；请备份合成报告或改 `--out-dir`）；
5. 把结果和 badcase 清单写入组会验收记录，回写主文档第十章 B4 勾选。

> 结论：B1/B2/B3 代码完成；B4 已准备评估基础设施与合成回归基准，**人工标注验收待真实数据和三人时间**（不能拿合成 100% 代替真实 ≥85%/≥90%）。
