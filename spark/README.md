# 成员 B：Spark 清洗与研判

本目录包含 `job1_clean → job2_label → job3_risk → job4_diff` 四个 Spark 作业，以及不依赖 Spark 的本地参考管线。规则内核在仓库根目录的 [`stone_core/`](../stone_core/__init__.py)，Spark 作业、后端人工改判重算、本地演示管线全部调用同一套函数，避免口径漂移。

## 1. 文件导航

| 路径 | 作用 |
|---|---|
| [`config/pain_dict.txt`](../config/pain_dict.txt) | 全组共享痛点词表 v1.1（12 个 code、权重档位、关键词） |
| [`stone_core/textnorm.py`](../stone_core/textnorm.py) | 规范化：NFKC 全角→半角、OpenCC char map 繁→简、emoji 占位、连续标点折叠、≤500 截断 |
| [`stone_core/cleaning.py`](../stone_core/cleaning.py) | job1 口径：去重、去噪、字段规整、run report 计数 |
| [`stone_core/sentiment.py`](../stone_core/sentiment.py) | 情感词典 + 否定翻转 + 程度词 + 疑问/假设过滤 |
| [`stone_core/labeling.py`](../stone_core/labeling.py) | 单条评论 v1 规则打标（情感 + 痛点 + 证据 span + 软广 + 水军阈值 + 复核原因） |
| [`stone_core/ads.py`](../stone_core/ads.py) | 软广/导流/竞品抹黑规则（promote / deride / guide） |
| [`stone_core/shill.py`](../stone_core/shill.py) | 水军 simhash 特征与公式（纯 Python 参考实现 + Spark 侧用同一公式） |
| [`stone_core/scoring.py`](../stone_core/scoring.py) | risk_score、credibility、top_defects、conclusion、trend、diff、机型合并 factors |
| [`stone_core/rowkeys.py`](../stone_core/rowkeys.py) | HBase RowKey / salt 的唯一 Python 实现 |
| [`stone_core/hbase_plans.py`](../stone_core/hbase_plans.py) | 写给成员 A 的 HBase Put 计划（JSONL） |
| [`spark/jobs/job1_clean.py`](jobs/job1_clean.py) | raw JSONL → ODS Parquet + t_comment.cf_b 计划 |
| [`spark/jobs/job2_label.py`](jobs/job2_label.py) | ODS → 水军/打标 → 带标签 Parquet + cf_a/pain_index/review_queue 计划 |
| [`spark/jobs/job3_risk.py`](jobs/job3_risk.py) | 按 bv×batch 计算风险聚合 → agg JSON + t_agg 计划 |
| [`spark/jobs/job4_diff.py`](jobs/job4_diff.py) | 两批次 diff / trend → diffs JSON + t_agg.trend 计划 |
| [`spark/src/stone_spark/local_pipeline.py`](src/stone_spark/local_pipeline.py) | 参考实现：不用 Spark/HBase，按同一口径生成 demo 输出与后端 fixture |
| [`tests/core/`](../tests/core/) | 纯函数单元测试（无 Spark/PyTorch 等重依赖） |

## 2. 环境与运行

已验证组合：**PySpark 3.5.10 + Python 3.12 + Java 17**（Windows 11 本地 `local[1]`）。
建议用独立 Python 环境；[`spark/requirements.txt`](requirements.txt) 已锁定 PySpark 3.5.10。Windows 本地还需要：
- `JAVA_HOME` 指向 JDK 17；
- `HADOOP_HOME` 下有 `winutils.exe` / `hadoop.dll`（Hadoop 3.x winutils）；
- 若缺少 `tzdata`，`stone_core.sentiment/shill` 已对 Asia/Shanghai 做 UTC+8 固定偏移兜底，但仍建议 `pip install tzdata`。

> 经验记录：本机 PySpark 4.0.1 在 Windows 上 Python worker 崩溃/连接重置；PySpark 3.5.10 + Python 3.12 稳定。代码只使用 3.5 起通用的 DataFrame API，Linux 集群可运行 3.5.x。

### 2.1 单批次四个作业

```powershell
# 环境准备（路径按本机修改）
$env:JAVA_HOME = 'C:\path\to\jdk-17'
$env:HADOOP_HOME = 'C:\path\to\hadoop'          # bin/ 下有 winutils.exe + hadoop.dll
$env:PYSPARK_PYTHON = 'C:\path\to\python.exe'   # Python 3.12 环境
$env:STONE_SPARK_LOG_LEVEL = 'WARN'

python spark/jobs/job1_clean.py --batch 20260105 --raw-root sample_data/raw --output-root build/spark
python spark/jobs/job2_label.py --batch 20260105 --output-root build/spark
python spark/jobs/job3_risk.py  --batch 20260105 --output-root build/spark
python spark/jobs/job4_diff.py  --batch 20260105 --output-root build/spark

# 下一批次自动以 20260105 为基线（也可 --prev-batch none / --prev-batch 20260105）
python spark/jobs/job1_clean.py --batch 20260112 --raw-root sample_data/raw --output-root build/spark
python spark/jobs/job2_label.py --batch 20260112 --output-root build/spark
python spark/jobs/job3_risk.py  --batch 20260112 --output-root build/spark
python spark/jobs/job4_diff.py  --batch 20260112 --output-root build/spark
```

- `--raw-root` 默认 `STONE_RAW_DIR` 或 `<repo>/raw`；`--output-root` 默认 `STONE_OUTPUT_DIR` 或 `<repo>/spark/output`。
- `--master` 可覆盖；未指定时 Windows 默认 `local[1]`（避免多 Python worker 连接重置），其他系统默认 `local[*]`。正式集群请用 `STONE_SPARK_MASTER=yarn` 或 `--master`。Windows 本地不要用 `local[*]` 跑 UDF 较重的 job2（本机曾遇 SocketException 连接中止；`local[1]` 稳定）。
- 真实集群需把 `stone_core` 打包到 executor（如 `spark-submit --py-files dist/stone_core.zip ...`），因为 `job2` 的 Python UDF 导入 `stone_core`。`pain_dict.txt`/`guide.json` 在 driver 读取后随闭包序列化；也可在 executor 配 `STONE_CONFIG_DIR`。
- Spark 输出目录都支持共享盘/本地路径；v1 默认按本地挂载路径处理（未直接用 HDFS Java API），A 的生产调度可把共享盘挂到 driver/executor 或改成 HDFS URI + 相应读取方式。

### 2.2 本地参考管线（不需要 Spark/HBase）

```powershell
python spark/src/stone_spark/local_pipeline.py `
  --raw-root sample_data/raw `
  --output-root build/demo `
  --fixture backend/fixtures/demo_db.json `
  --pending-latest-bvs "BV1P10DEMO01,BV1G20DEMO02" `
  --now "2026-12-22T10:00:00+08:00"
```

它生成与 Spark 作业同目录结构的 JSONL/JSON 参考输出，并生成后端 `backend/fixtures/demo_db.json`（模拟已复核发布态；`--pending-latest-bvs` 中的视频最新批次保持 `pending_review`）。`backend/fixtures/demo_db.json` 已随仓库提供，可直接启动后端，不必每次重跑。

## 3. 输入 / 输出契约

### 3.1 raw 输入（由 A 产出，B 只读）

- `raw/comment/{batch}/{bv}.jsonl`：`bv,aid,batch,rpid,parent,root,reply_type(main|sub),mid_hash,ctime,like,content,location,rcount,is_up_reply`
- `raw/danmaku/{batch}/{bv}.jsonl`：`bv,aid,batch,dm_id,progress_sec,content,mode`（可带 `ctime` 可选）
- `raw/bv_meta/{batch}.jsonl`：`bv,aid,title,desc,pubdate,duration,reply_total,seed_type`（可选 `owner_mid_hash`；需脱敏，不能有明文）

同批次 raw 是**累计快照**（旧评论也在本批文件中）；`bv+rpid` / `bv+dm_id` 去重。样例输入见 `sample_data/raw/`（合成虚构数据）。

### 3.2 输出目录

| 相对 `output-root` | 生成者 | 说明 |
|---|---|---|
| `ods/comment/batch={batch}/` | job1 | 清洗后 ODS Parquet。字段见 [`schemas.py`](src/stone_spark/schemas.py) |
| `ods/danmaku/batch={batch}/` | job1 | 清洗后弹幕 Parquet |
| `labeled/comment/batch={batch}/` | job2 | ODS 字段 + `shill_score` + 标签字段 `sentiment,conf,pain_codes(array<string>),evidence(JSON string),risk,is_ad,ad_type,ad_confidence,shill_flag,shill_suspect,weight,invalid,review_reasons,label_version` |
| `labeled/danmaku/batch={batch}/` | job2 | ODS 字段 + `pain_codes`(逗号串), `sentiment`, `conf`, `label_version` |
| `hbase_plans/{batch}/job1_comment_b/` | job1 | t_comment.cf_b Put 计划（JSONL） |
| `hbase_plans/{batch}/job2_comment_a/` | job2 | t_comment.cf_a Put 计划 |
| `hbase_plans/{batch}/job2_pain_index/` | job2 | t_pain_index Put 计划 |
| `hbase_plans/{batch}/job2_review_queue/` | job2 | t_review_queue Put 计划 |
| `hbase_plans/{batch}/job2_danmaku_a/` | job2 | t_dm.cf_a Put 计划 |
| `hbase_plans/{batch}/job3_agg/` | job3 | t_agg 初始列（`publish_status=pending_review`） |
| `hbase_plans/{batch}/job4_agg_trend/` | job4 | 只含 `g:trend`，Put 时不要覆盖其它列 |
| `agg/{batch}/{bv}.json` | job3→job4 | 聚合结果全量 JSON（便于本地后端/demo 读取或排错） |
| `diffs/{batch}/{bv}.json` | job4 | `added/removed` rpid 列表 + `new_bad_rate` + trend |
| `run_reports/{batch}_job{1..4}.json` | 各自 | 运行报告：输入/输出/丢弃计数/耗时/风险分布/水位等 |

HBase Put 计划 JSONL 每行：
```json
{"table":"ns_stone:t_comment","row_key":"0a|BV1xxx|20260105|123","cells":{"b:content":"...","b:like":"3","a:pain_codes":"..."}}
```
`cells` 键为 `family:qualifier`，值统一为字符串；A 的加载器按表/RowKey 直接写到对应列族即可。详见交接文档。

## 4. 算法口径（v1.1 固化）

### 4.1 清洗（job1）

- 去重键评论 `bv+rpid`（重复保留 like 更高、ctime 更新的记录），弹幕 `bv+dm_id`。
- 丢弃并计数：`empty_content`、`pure_emoji_symbol`（含仅标点/仅 emoji）、`short_noise`（规范化后有效字数 ≤4 且未命中任何痛点词，如 666 / 来了 / 支持）、`missing_key`、`missing_mid_hash`、`invalid_record`、`invalid_json`。
- 规范化：NFKC 全角→半角；OpenCC `TSCharacters` 单字映射繁→简（vendored，见 `stone_core/data/README.md`）；Unicode emoji/B站常见 `[doge]` 占位 `[EMOJI]` 并折叠连续占位；连续相同标点折叠；空白归一；截断 ≤500 字符（不截断半个占位符）。
- `location` 只保留省级（`normalize_province` 仅清理后缀）；`mid_hash` 原样来自爬虫（B 不解哈希、不接触明文）。

### 4.2 痛点词表 + 情感 + 证据（job2）

`config/pain_dict.txt` 每行：`pain_code<TAB>中文名<TAB>high|mid|low<TAB>关键词|…`。权重高=1.5 / 中=1.0 / 低=0.5。枚举严格锁定 12 个 code，改枚举/重复关键词会解析失败。

- 关键词最长匹配且不重叠（“基站漏水”覆盖“漏水”）。
- 每条命中判断 `negated`（否定/避免/消除，前缀 8 字窗口 + 同句尾部否定；剔除“非常/特别/不过/不错/会不会/算不算”等非否定干扰）、`speculative`（问句、假设、希望/担心/建议等）。
- 只有最终 `sentiment == neg` 且存在未被否定/非假设的痛点命中，才写入 `pain_codes` 和证据 span；`不缠毛`、`没有漏水`、`避障很灵敏`、`会不会漏水？` 不计入缺陷。
- 情感：正/负词典最长匹配 + 否定翻转 + 程度词（太/很/非常… ×1.25、有点/稍微… ×0.7）+ 反义/削弱场景（“噪音比想象中小/噪音控制得不错”判正面）+ 混合评论置信度惩罚。关键词/词典均为 v1 可解释规则。
- 置信度 `conf`：明确负面并命中痛点时至少 0.82；混合/疑问句压低；`conf < 0.6` 进 `t_review_queue`（reason=`low_conf`）。
- 痛点关键词为中性名词（如“配件/客服/售后/建图”）时，靠情感词判断褒贬；词表已避免单独裸词“客服/售后”带来的误报。

### 4.3 软广识别（v1 关键词 + 人工复核）

- 规则见 `stone_core/ads.py`：`guide` 导流（加微/私我/主页链接/评论链接）、`promote` 带货（领券/到手价/直播间/淘宝搜…领券）、`deride` 竞品拉踩（追觅吊打石头/别买石头…）。
- 单说“在京东买的”“直播间说……”不判软广；必须有行动号召短语组合。命中 → `is_ad=true` + `ad_type` + 置信度，且写复核队列（`ad_review`）。

### 4.4 水军识别 v1

按 `mid_hash` 聚合（仅评论文本 + 时间，不爬用户主页）：

- `f1`：单日最高发评数，`norm(f1)=min(1, max_daily/20)`（≥20 记满分）
- `f2`：与该用户**其他用户**评论 simhash 汉明距离 ≤3 的评论占比（4×16bit band 分桶自连接求候选，再验证距离；不和自己比）
- `f3`：同用户同文案跨 bv 复用的评论占比
- `f4`：任意 5 分钟（300s）窗口最高发评数，`norm(f4)=min(1, max_5min/10)`
- `shill_score = 0.4·norm(f1) + 0.3·f2 + 0.2·f3 + 0.1·norm(f4)`（四舍五入 4 位）
- `shill_score >= 0.8` 判水军（`shill_flag`）；`0.5 <= score < 0.8` 为疑似（`shill_suspect`，进复核队列 reason `shill_suspect`）。
- 统计权重：水军/软广评论 `weight=0.2`，否则 `1.0`；`invalid = shill_flag or is_ad`。

simhash：规范化后取汉字单字 + 连续字母数字词为 token，`blake2b(64bit)` 加权，64 维多数投票；64 位 signed long 用 blake2b 保证跨 Spark task 稳定。Windows PySpark 返回 LongType 时转 signed64，band 计算时再 mask 回无符号。

### 4.5 风险分 / 可信度 / 结论（job3）

以 bv×batch 为口径（按 `t_comment` 当前批次全部主评 + 楼中楼）：

- 有效样本 `N = total − 水军 − 软广`（并集去重）；`weight = 1.0`（有效）/ `0.2`（水军或软广）
- `neg_rate = valid 中 sentiment=neg 数 / N`
- `aftersale_ratio = (AFTERSALE_DISPUTE + WARRANTY_DENY + REPAIR_COST 的加权负面提及) / N`
- `pain_density = 全部 pain_code 的加权负面提及 / N`（一条评论命中 k 个 code 记 k 次提及；水军/软广按 0.2 权重计入分子，分母 N 不含它们）
- `followup_worse = max(楼中楼有效样本负面率, 跨批次新增有效评论负面率)`；跨批次新增 = 当前 rpid 集合 − 上一批 rpid 集合（job3 读上一批 labeled；无上期时新增率记 0）
- `risk_score = round(100 × (0.40·neg_rate + 0.30·min(1, 2·aftersale_ratio) + 0.20·min(1, pain_density/0.25) + 0.10·followup_worse))`
- `risk_level`: ≥70 高危 / 45–69 中危 / <45 低危
- `credibility = (N/total) × min(1, log10(N+1)/3)`；`credibility<0.3` 报告标注“样本不足，结论仅供参考”
- `top_defects`: 每个有提及的 pain_code，`mention_weighted=Σweight`、整数 `mention=round(mention_weighted)`、`rate=mention_weighted/N`、`severity_raw=mention_weighted×权重档`，按 raw 降序；归一化 `ratio=raw/max_raw`，≥0.66 高、≥0.33 中、否则低（`severity` 为中文高/中/低 + `severity_key`）。
- `conclusion` 按 6.6 模板拼接（有效样本 N、负面占比、TOP3 痛点名、售后相关加权提及数、典型摘句来自严重度最高的售后缺陷证据、建议取最高缺陷对应的 guide.advice）。
- `factors` 额外保存全部计数（total/valid_n/invalid_n/shill_n/ad_n/neg_count/aftersale_weighted/pain_weighted/sub_valid_n/sub_neg_count/new_added_valid_n/new_bad_count 及比率），后端机型级聚合直接相加计数后用同一公式重算，不平均各视频分数。
- 发布态：job3 写 `g:publish_status=pending_review`，`reviewer/published_at` 为空；组长后台发布后才对前台可见 conclusion/trend。

### 4.6 批次 diff / trend（job4）

- `compute_diff`: 当前与上一批 `rpid` 集合差；输出 `added`、`removed`、新增有效样本数、新增差评率（未发布内部用）。
- `compute_trend`: 对每个 pain_code 输出 `{prev,curr,delta,direction,note}`（prev/curr 为 `round(加权提及数)`）。
  - 上期为 None（首批）：`note=首次研判，无上期基线`
  - 上升：新增有效负面评论中 sub（楼中楼）更多 → `新增差评集中在追评`；主评更多 → `新增差评集中在主评`；相等 → `主评与追评均有新增`；无新增可归因 → `较上期上升`
  - 下降 → `较上期减少`；持平 → `与上期持平`
- job4 只写 `g:trend` 计划，不覆盖 job3 写的其它列；同时更新本地 `agg/{batch}/{bv}.json` 追加 trend。

## 5. 测试与校验

```powershell
# 纯规则单测（无需 pyspark）
python -m pytest tests/core -q
# 200 条合成开发基准 + 调优报告
python evaluation/evaluate.py --write-report
```

- 41 个 `tests/core` 用例覆盖：词表契约、规范化、繁简/emoji、否定/疑问/混合情感、软广、证据 span、水军公式/simhash、风险边界、型号合并、RowKey、HBase plan。
- 合成 200 条基准（`evaluation/annotation_set_200.jsonl`）结果见 `evaluation/TUNING_REPORT.md`；**它是模板银标，不是 B4 的人工评估验收**（人工 200 条仍待三人按 `evaluation/ANNOTATION_GUIDE.md` 完成）。
- 本次交付在 Windows 上以 PySpark 3.5.10 + Python 3.12 实跑 2 个 demo 批次 × 4 个 job，并把 `agg`、`risk_score`、`factors`、`top_defects`、`trend` 与本地参考管线逐项对比完全一致（脚本外工具记录，不进入仓库）。
- `job2` 注意：在 Windows 本地使用 `local[1]`；本机 PySpark 4.0.1 的 Python worker 不稳定，不推荐。
