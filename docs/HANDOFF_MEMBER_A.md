# 成员 A 交接文档：数据库交互与采集接入待办

> 版本：v1.1（对应项目文档 v1.1）｜编写：成员 B/C｜读者：成员 A、组长
>
> 背景约定：成员 A 不在期间，B（清洗研判）与 C（API + 前端）已经把**所有不依赖 HBase 的代码**写完，并用合成样例 + JSON fixture 跑通全链路。本文件是 A 归队后的施工图：只需要补「采集/落库适配」，不需要改 B/C 的规则、接口或页面。
>
> 读完后如需改契约（字段/枚举/RowKey/接口），按项目文档第九章先群里同步并回写文档版本。

---

## 0. 五分钟看懂现状

### 0.1 现在可以直接跑的东西（不需要 A、不需要 HBase）

```powershell
# 根目录，Python 3.11+（本机验证 3.14.2；Spark 另用 3.12）
pip install -r backend/requirements-dev.txt
python -m pytest                       # 41 个 stone_core 单测 + 10 个后端 API 集成测试（见 §8）
python scripts/compliance_check.py --write-report
python -m uvicorn backend.app.main:app --host 127.0.0.1 --port 8000
# 打开 http://127.0.0.1:8000/ 或 /report/BV1V20DEMO03、/machines、/guide、/admin
```

默认 `STONE_DATA_MODE=json`，读取 [`backend/fixtures/demo_db.json`](../backend/fixtures/demo_db.json)。这是 B 的本地管线用 `sample_data/raw`（**全部虚构**）生成的后端快照；其中发布状态是 demo 预置模拟，不是组长真实审批。

成员 B 的 4 个 Spark job 已在本机实跑验证（PySpark 3.5.10 + Python 3.12 + Java 17，Windows `local[1]`），结果与本地参考管线逐项一致；说明见 [`spark/README.md`](../spark/README.md)。B 的输出不是直接写 HBase，而是写 **HBase Put 计划 JSONL**，由 A 的加载器/作业落库（§3）。

### 0.2 还空着、明确由 A 补的东西

| 编号 | 缺失内容 | 落点 / 现状 |
|---|---|---|
| A-1 | 真实 raw 数据 & seed_bv.csv 维护 | `raw/` 目录约定见 §2；当前仅 `sample_data/raw` 虚构样例 |
| A-2 | HBase 建表（含修正 DDL / SPLITS，见 §5） | 文档 5.5 有笔误/不一致，详见 §5.1 |
| A-3 | 把 B 的 HBase Put 计划落库（首批 HFile bulkload + 日常 Put） | 计划格式/路径见 §3；`sample_data` 跑一遍即可联调 |
| A-4 | 实现 `HbaseRepository` 全部仓储方法（或 Java hbase-sdk bridge） | 骨架 [`backend/app/repositories/hbase_repo.py`](../backend/app/repositories/hbase_repo.py)，接口 [`base.py`](../backend/app/repositories/base.py)，方法逐条契约见 §6 |
| A-5 | 批次触发请求的真实消费（爬虫 → job1→job4 → 落库） | `/admin/batches/trigger` 目前只入队 `queued` 记录（§7.6） |
| A-6 | 生产环境后台数据存储（种子/机型映射/触发请求/审计） | demo 用 fixture；生产建议见 §7.5 |
| A-7 | HBase 模式的验收/压测/脱敏 grep | 完成后按 §8 命令切换模式复验 |

> `STONE_DATA_MODE=hbase` 时服务能启动，但 health 为 `degraded`，所有数据接口由 `ServiceUnavailableError` 返回 503，提示“HBaseRepository 尚未由成员 A 实现”。不会悄悄连假数据。

### 0.3 数据流（B/C 已实现的部分标 ✅）

```
raw/{comment,danmaku,bv_meta}          ← 成员A爬虫（A-1，待补）
        │ ✅ B job1_clean（ODS Parquet + t_comment.cf_b 计划）
        ▼
✅ B job2_label（水军/情感/痛点/证据/软广 → labeled + cf_a + t_pain_index + t_review_queue 计划）
        │               ✅ B job3_risk（t_agg 初始列，publish_status=pending_review）
        │               ✅ B job4_diff（只更新 t_agg.trend）
        ▼
【A-3 / A-4】把计划写进 ns_stone:* 并用 HbaseRepository 读出来
        ▼
✅ C FastAPI（7 个正式接口 + 管理扩展，统一脱敏）→ ✅ C 无构建 Vue3 页面 P1~P4
        ▼
✅ 组长在 /admin 复核队列、发布/撤回 conclusion
```

---

## 1. 关键约定（先背下来，避免跨语言口径错）

### 1.1 命名与单位

- 表前缀固定 `ns_stone:`；RowKey 分隔符是半角 `|`。
- `batch = yyyyMMdd`；`seed_type` 枚举已固化为 `review | unboxing | followup`（B/C 的映射中文名：评测横评 / 开箱上手 / 追评·长期使用·售后踩坑）。
- `pain_code` 是 [`config/pain_dict.txt`](../config/pain_dict.txt) 的 12 个枚举之一。
- 所有 HBase 列值按 UTF-8 字符串存取；JSON 列使用紧凑 `ensure_ascii=false` JSON 字符串。
- 时间：`ctime/pubdate` 为 Unix 秒；报告里的 `date` 由后端按 `Asia/Shanghai` 格式化为 `YYYY-MM-DD`。

### 1.2 RowKey 公式（Python 唯一实现 [`stone_core/rowkeys.py`](../stone_core/rowkeys.py)，Java 必须一字不差）

| 表 | RowKey |
|---|---|
| `t_bv_meta` | `bv` |
| `t_comment` | `salt\|bv\|batch\|rpid` |
| `t_dm` | `salt\|bv\|progress\|dm_id` |
| `t_pain_index` | `pain_code\|salt\|bv\|batch\|rpid` |
| `t_agg` | `bv\|batch` |
| `t_review_queue` | `batch\|rpid` |

**salt 公式（项目文档只写 `hash(bv+rpid)%16`，这里固化为跨语言可复现的 MD5 版本）：**

```text
key  = UTF-8 bytes of (bv + str(rpid))       # 注意没有任何分隔符，bv 直接拼接 id 字符串
salt = format( (MD5(key)[0] & 0xFF) % 16 , "02x" )   # 结果 00..0f 两位小写十六进制
```

- `t_dm` 的 salt 把 `rpid` 换成 `dm_id`；`t_pain_index` 的 salt 仍用 `bv+rpid`（不是 pain_code）。
- `t_dm` 的 `progress` 是**10 位十进制零填充秒**：`progress_sec=12 → "0000000012"`，保证字典序=时间序。
- Java 参考实现（A 可直接用）：

```java
static String salt(String bv, String id) throws Exception {
    byte[] d = MessageDigest.getInstance("MD5").digest((bv + id).getBytes(StandardCharsets.UTF_8));
    return String.format("%02x", (d[0] & 0xFF) % 16);
}
static String commentRowKey(String bv, String batch, String rpid) throws Exception {
    return salt(bv, rpid) + "|" + bv + "|" + batch + "|" + rpid;
}
static String dmRowKey(String bv, long progressSec, String dmId) throws Exception {
    return salt(bv, dmId) + "|" + bv + "|" + String.format("%010d", progressSec) + "|" + dmId;
}
static String painRowKey(String code, String bv, String batch, String rpid) throws Exception {
    return code + "|" + salt(bv, rpid) + "|" + bv + "|" + batch + "|" + rpid;
}
```

**对拍向量（A 写完先跑这 7 个）：**

| 输入 | 期望输出 |
|---|---|
| `salt("BV1P10DEMO01","7300000000000001")` | `0d`（MD5 首字节 `0xcd`） |
| `commentRowKey` 同上 `batch=20260105` | `0d\|BV1P10DEMO01\|20260105\|7300000000000001` |
| `salt("BV1P10DEMO01","882026010500")` | `00`（MD5 首字节 `0xb0`） |
| `dmRowKey("BV1P10DEMO01", 12, "882026010500")` | `00\|BV1P10DEMO01\|0000000012\|882026010500` |
| `painRowKey("NOISE","BV1P10DEMO01","20260105","7300000000000001")` | `NOISE\|0d\|BV1P10DEMO01\|20260105\|7300000000000001` |
| `t_agg` `bv=BV1P10DEMO01,batch=20260105` | `BV1P10DEMO01\|20260105` |
| `t_review_queue` `batch=20260105,rpid=7300000000000001` | `20260105\|7300000000000001` |

（`rpid` 统一按十进制数字字符串处理，不要转成带 `.0` 的浮点或科学计数法。）

### 1.3 脱敏红线（后端服务层已经做了，但 adapter 不能泄露）

- HBase 里**只存 `mid_hash`**（爬虫用 `SHA256(mid+盐)` 得到，B/C 不接触明文 mid、不存昵称）；绝不把明文 mid/昵称写进 HBase、日志、错误信息。
- API 只返回 `用户**<mid_hash 末 4 位>` 与 `UP主**<owner_mid_hash 末 4 位>`；`HbaseRepository` 可以返回 `mid_hash` 给服务层脱敏，但**不要打印、不要放到异常消息/日志**。
- `location` 只保留省级；后端响应不暴露 `location` 字段（合规脚本会审计）。
- 后端 `scripts/compliance_check.py` 会自动 grep 所有 GET 响应是否包含完整 mid_hash/敏感键。HBase 模式跑通后请再跑一遍。

---

## 2. raw 数据交接（A-1）

B 的 job1 已按项目文档 4.4 的 schema 实现，A 只需保证落盘字段：
- 评论：`bv,aid,batch,rpid,parent,root,reply_type,mid_hash,ctime,like,content,location,rcount,is_up_reply`
- 弹幕：`bv,aid,batch,dm_id,progress_sec,content,mode`（`ctime` 可选，B 的清洗用它仅作去重排序兜底）
- `raw/bv_meta/{batch}.jsonl`：`bv,aid,title,desc,pubdate,duration,reply_total,seed_type[,owner_mid_hash]`
  - **`owner_mid_hash` 是建议新增的可选字段**（文档 4.5 原 schema 没有，但 C 的 P1 需要展示“UP主（脱敏）”；缺省时 API `up=null`，页面不显示，不会报错）。
  - `seed_type` 请用 `review|unboxing|followup` 三值；如果爬虫现有字段值不同，请在写入 raw 前映射。
- 同批次 raw 是**累计快照**：每批重抓的主评包含历史老评论（同 rpid），新评论 rpid 才会被 job4 识别为 `added`。楼中楼同理；`rcount` 随新追评更新。样例可对照 `sample_data/raw/`。
- raw 目录建议放共享盘或 HDFS 挂载；B 的 job 用 `--raw-root` 指定，默认 `STONE_RAW_DIR` 或 `<repo>/raw`。
- A 的 `seed_bv.csv` 由组长维护（样例见 [`config/seed_bv.sample.csv`](../config/seed_bv.sample.csv)）；P4 后台里的“种子 BV 管理/批次触发”目前是 **admin 扩展数据的 demo 实现**，生产可让 A 的采集调度读同一个白名单存储。

---

## 3. B 的 HBase Put 计划：目录、格式、加载顺序（A-3）

### 3.1 文件位置

以 `output-root`（`STONE_OUTPUT_DIR`，默认 `spark/output`）为根：

| 目录（每个目录含 Spark text part 文件；本地参考管线为 `part-00000.jsonl`） | 目标表 | 写入列族 |
|---|---|---|
| `hbase_plans/{batch}/job1_comment_b/` | `ns_stone:t_comment` | `b:*` |
| `hbase_plans/{batch}/job2_comment_a/` | `ns_stone:t_comment` | `a:*` |
| `hbase_plans/{batch}/job2_pain_index/` | `ns_stone:t_pain_index` | `i:*` |
| `hbase_plans/{batch}/job2_review_queue/` | `ns_stone:t_review_queue` | `q:*` |
| `hbase_plans/{batch}/job2_danmaku_a/` | `ns_stone:t_dm` | `a:*` |
| `hbase_plans/{batch}/job3_agg/` | `ns_stone:t_agg` | `g:*`（初始全组列） |
| `hbase_plans/{batch}/job4_agg_trend/` | `ns_stone:t_agg` | `g:trend`（**只更新这一列**） |

每行一个 JSON 对象，UTF-8：

```json
{
  "table": "ns_stone:t_comment",
  "row_key": "0d|BV1P10DEMO01|20260105|7300000000000001",
  "cells": {
    "b:content": "用了两个月,基站底下全是水,...",
    "b:like": "128",
    "a:pain_codes": "BASESTATION_LEAK,AFTERSALE_DISPUTE"
  }
}
```

- `cells` 的键一律是 `family:qualifier`（`b:content`、`a:pain_codes`、`i:excerpt`、`g:top_defects`、`q:labels` …），值一律字符串。落库时按 `table` 路由，按 `row_key` 构造 `Put`，按下发 cells 更新对应列族/qualifier；**不要整行覆盖**，尤其 `job4_agg_trend` 只能用 Put 更新 `g:trend`。
- 每个 part 文件都是标准 JSON Lines；Spark 写出的 `part-*` 没有扩展名，A 的加载器读取目录下所有非隐藏文件即可（本地参考管线写的是 `part-00000.jsonl`）。
- 计划可直接用于 **日常增量 Put**（建议 500~1000 条/flush）；首批全量建议 A 用 HFile bulkload 或批量 Put，按文档 5.6。

### 3.2 建议加载顺序与注意点

1. `job1_comment_b` → `t_comment` cf_b（主评 + 楼中楼原始字段；`b:parent`/`b:rcount` 已额外写入，见 §4.2）。
2. `job2_comment_a` → `t_comment` cf_a；`job2_pain_index` → `t_pain_index`；`job2_review_queue` → `t_review_queue`；`job2_danmaku_a` → `t_dm` cf_a。
   - **`t_dm` 原始行 `d:` 由 A 的爬虫/落库写**，RowKey 必须和 §1.2 一致；B 的 job2 计划只写 `a:` 列。如果原始 dm 行还没写，先让 A 写 `d:` 或让 Put 合并到同一 RowKey。
   - **`t_review_queue` 重复加载保护**：job2 计划里 `q:status=pending`；如果该 `batch|rpid` 已经存在且状态不是 pending（组长/管理员已处理），A 的 `enqueueReview`/加载器应**跳过或保留已有状态、reviewer、reviewed_at、resolution**，不要被重跑覆盖。
   - `t_pain_index.i:score` 是**统计权重**（正常 1.0 / 水军或软广 0.2），不是严重度；`i:conf` 是标签置信度，`i:excerpt` ≤80 字摘录。
3. `job3_agg` → `t_agg` 全量写入该 `bv|batch` 行（`publish_status=pending_review`、`reviewer=""`、`published_at=""`、`computed_at`、`model_version=risk-v1.1`）。**重算该批次会重置发布状态为待复核**，需组长重新发布。
4. `job4_agg_trend` → 只 Put `g:trend`（可先 Get 再合并后 Put；直接 Put 部分 qualifier 也不会动其它列）。必须在上一步之后加载。

### 3.3 当前首版 `t_agg` 初始列（job3）

`g:risk_score`、`g:risk_level`、`g:credibility`、`g:conclusion`、`g:top_defects`(JSON)、`g:factors`(JSON)、`g:publish_status=pending_review`、`g:reviewer=""`、`g:published_at=""`、`g:computed_at`(ISO时间)、`g:model_version=risk-v1.1`、`g:batch`。
job4 追加 `g:trend`(JSON)。其中 `g:factors`、`g:publish_status`、`g:reviewer`、`g:published_at`、`g:computed_at`、`g:model_version`、`g:batch` 是相对文档 5.1 列表的**新增列**；C 的机型对比强依赖 `factors`，请务必落库（见 §9 待回写文档项）。

---

## 4. 表结构 / 列族明细（A-4 读 HBase 时按此解析）

### 4.1 `ns_stone:t_bv_meta`（A 写入，后端只读）

RowKey = `bv`；cf `v`：`v:aid,v:title,v:desc,v:pubdate,v:duration,v:seed_type,v:reply_total`，可选 `v:owner_mid_hash`。`list_videos`/`get_video` 返回 dict：`{bv,aid,title,desc,pubdate,duration,seed_type,reply_total,owner_mid_hash?}`；数字转 int，`owner_mid_hash` 可以返回给服务层，服务只输出 `up:"UP主**xxxx"`。

### 4.2 `ns_stone:t_comment`（B 写计划，A 落库；后端读）

RowKey `salt|bv|batch|rpid`。每个批次同一评论一行（跨批次多行，正常）。

- **cf `b`（B job1 写，只读原文）** 列限定符：
  `b:content`（规范化后 ≤500 字）、`b:like`、`b:mid_hash`、`b:location`（省级）、`b:reply_type`（`main|sub`）、`b:root`（主评 rpid；主评为空可省略）、`b:parent`（**新增**，楼中楼被回复的 rpid，可空）、`b:ctime`、`b:is_up_reply`（`"true"/"false"`）、`b:rcount`（**新增**，该主评楼中楼计数；用于 UI 展示/上下文）。
  - 原文档 5.1 的 cf_b 列表没有 `parent`、`rcount`，但 C 的楼中楼上下文和追评计数需要；B 计划已写入，请勿丢弃。
- **cf `a`（B job2 写；A 的 putCommentAI 回写）**：
  `a:pain_codes`（逗号分隔，如 `BASESTATION_LEAK,AFTERSALE_DISPUTE`；空串=无）、`a:sentiment`（`pos|neg|neutral`）、`a:is_ad`（`true|false`）、`a:ad_type`（`promote|deride|guide|""`）、`a:shill_score`（4 位小数字符串）、`a:risk`（评论级 0~1 风险强度，保留小数）、`a:conf`（0~1 标签置信度）、`a:evidence`（JSON 数组字符串：`[{"code":"NOISE","keyword":"噪音大","start":5,"end":8,"excerpt":"..."}]`）、`a:review_reasons`（**新增**，逗号分隔：`low_conf,shill_suspect,ad_review` 或空）、`a:label_version`（`rules-v1.1` / 人工回写 `manual-v1`）。
  - 原文档 5.1 的 `a` 列表没有 `ad_type`、`review_reasons`、`label_version`；B 已写，需保留。
- `list_comments(bv,batch)` 返回的扁平 dict 字段（服务层和 fixture 一致）：
  `bv,batch,rpid,parent,root,reply_type,mid_hash,ctime,like,content,location,rcount,is_up_reply, sentiment,conf,pain_codes(list),evidence(str JSON),is_ad(bool),ad_type,ad_confidence?,shill_score,shill_flag,shill_suspect,risk,weight,invalid,review_reasons(list),label_version`
  - 从 RowKey 解析 `bv,batch,rpid`；`is_up_reply/is_ad` 转 bool；数字列转 int/double；`pain_codes` 按逗号切 list；`review_reasons` 同理。
  - **缺省推导**：`shill_flag = shill_score>=0.8`；`shill_suspect = 0.5<=shill_score<0.8`；`invalid = shill_flag or is_ad`；`weight = 0.2 if invalid else 1.0`；若 cf_a 缺失/为空，返回 `sentiment="neutral", conf=0.0, pain_codes=[], evidence="[]", is_ad=False, ad_type=None, shill_score=0.0, risk=0.0, review_reasons=[], label_version=""`，并按上述规则算 weight/invalid。`ad_confidence` 可给 0.0（API 证据不展示它）。
  - `location/mid_hash` 仅服务层内部使用，**绝不能出现在 HTTP 响应中**。

### 4.3 `ns_stone:t_pain_index`（B job2 写；后端读）

RowKey `pain_code|salt|bv|batch|rpid`；cf `i`：`i:excerpt`、`i:conf`、`i:score`（1.0/0.2 统计权重）。
`list_pain_index(pain_code,bv,batch)` 返回 `[{pain_code,bv,batch,rpid,excerpt,conf(float),score(float)}]`。
- 后端 `get_evidence` 实际以 **t_comment 当前 `pain_codes` 为准**（人工改判后即时生效），用本表补 excerpt；所以 A 即使没及时清理旧索引，删除/改判也不会把陈旧证据露出来；但 `replace_pain_index_for_comment` 仍建议实现（或下批重算覆盖）。
- SDK 固定方法 `scanPainEvidence(painCode,bv,batch)` 对应此表。

### 4.4 `ns_stone:t_agg`（B job3/job4 写，组长后台改发布状态；后端读）

RowKey `bv|batch`；cf `g`：见 §3.3。服务层 `list_aggregates/get_aggregate` 解析后返回 dict：
`bv,batch,risk_score(int),risk_level("高危|中危|低危"),credibility(float),conclusion,top_defects(list from JSON),factors(dict from JSON),trend(dict from JSON, 可空，旧行不存在则 {}),publish_status,published_at,reviewer,computed_at,model_version,trend_updated_at?`
- `publish_status` 只允许 `pending_review|published`；缺失的旧行按 `pending_review`（未发布）处理；**conclusion/trend 只有 published 才经 API 返回前台**。
- `save_aggregate` 由后台发布/改判调用：A 的适配器把上面全部 g 列（包括 JSON 列、factors、发布状态）Put 回去；`reviewer`、`published_at` 可为空串。注意 t_agg 的 JSON 列里 `ensure_ascii=False` 的中文没问题。
- 机型级风险由后端用各视频最新 published 的 `factors` 相加后按同一公式重算；**缺 factors 会导致 `/api/v1/machines` 返回 503 并提示补全**（不是前端 bug）。

### 4.5 `ns_stone:t_review_queue`（B job2 写初始 pending；后台处理时更新；后端读）

RowKey `batch|rpid`；cf `q`：
- 原契约：`q:content`、`q:labels`（JSON）、`q:conf`、`q:status`、`q:reviewer`
- **新增/已写入**：`q:bv`（必须，服务据此定位评论和聚合；job2 计划已写）、`q:reasons`（逗号串 `low_conf|shill_suspect|ad_review`）、`q:label_version`、`q:reviewed_at`、`q:resolution`（JSON：`{action,pain_code,resulting_pain_codes,publish_status?}`）。
- `status` 枚举：`pending|accepted|modified|dismissed`；服务层处理动作：`accept→accepted`、`override→modified`、`delete→dismissed`。
- `q:labels` 是 **AI 原始标签** JSON：`{pain_codes:[...],sentiment,is_ad,ad_type,shill_score,conf,weight,reasons?}`；`list_review_queue` 返回时 `labels` 应为 dict（解析 JSON），`reasons` 为 list（按逗号切），`conf` float。`resolution` 可解析为 dict（可选）。
- `save_review_item(item)` 要把 `resolution` 序列化 JSON 后写回；`q:status` 必须更新。前端改判/删除后，服务层还会调 `update_comment_ai`、`replace_pain_index_for_comment`、`save_aggregate`（全在本地 service 完成；A 只提供持久化原语）。
- SDK 固定方法 `enqueueReview(batch,rpid,content,labels,conf)` 对应初始入队；建议增加 `q:bv` 参数或在 `content` 之外传入。

### 4.6 `ns_stone:t_dm`（A 写 d: 原始；B job2 写 a: AI）

RowKey `salt|bv|progress|dm_id`（progress 10 位零填充）；cf `d`（A）：原文档 5.1 的 `content,mode,batch`（可加 `progress_sec`/`ctime` 可选）；cf `a`（B）：`a:pain_codes`（逗号串）、`a:conf`、`a:label_version`。t_dm 只保留最新一份；B 的 job2 每个批次计划只更新 a 列。当前 C 的页面/接口未展示弹幕原文（v1 范围），但表仍需按契约落库。

### 4.7 管理扩展数据（非核心表，但后端接口依赖）

`seed_bvs`、`machine_map`、`triggers`、`review_audit`、`guide`。demo 在 JSON fixture 里；生产 A 可选：
- 最小实现：JSON 侧车文件（如 `/var/lib/stone/admin_state.json`，加锁 + 原子替换），`HbaseRepository` 的对应方法读写它；或
- 建 HBase 表 `ns_stone:t_seed_bv`（行键 bv）、`ns_stone:t_machine_map`（行键 bv）、`ns_stone:t_trigger`（行键 id）、`ns_stone:t_review_audit`（行键时间+id）。
- `guide` 可直接读 `config/guide.json`；P3 只返回 `status=="published"` 的条目。guide 的组长审核/发布 v1 由改配置文件或后续表维护；C 未提供 guide 编辑页（不在文档 P1~P4 的必须按钮里，P3 只要求“组长审核后发布”的展示）。
- 要求返回 shapes 与 `JsonRepository` 一致（可直接对照 [`backend/app/repositories/json_repo.py`](../backend/app/repositories/json_repo.py) 读 fixture 后各方法返回）。

---

## 5. HBase DDL / 预分区：请先修正项目文档的 3 处笔误（A-2）

### 5.1 文档 5.5 的可直接执行语句有语法/布局问题

1. **`SPLITS` 不能写在 column family 描述里**。`create` 语法应为：列描述列表之后把 `SPLITS` 作为独立的表属性参数。示意（HBase shell）：

```hbase
create_namespace 'ns_stone'

create 'ns_stone:t_comment',
  {NAME => 'b', COMPRESSION => 'SNAPPY', BLOOMFILTER => 'ROW', VERSIONS => 1},
  {NAME => 'a', COMPRESSION => 'SNAPPY', VERSIONS => 3},
  SPLITS => ['01|','02|','03|','04|','05|','06|','07|','08|','09|','0a|','0b|','0c|','0d|','0e|','0f|']

-- t_dm 同构：列族 d + a，同样按 salt 16 分区
create 'ns_stone:t_dm',
  {NAME => 'd', COMPRESSION => 'SNAPPY', BLOOMFILTER => 'ROW', VERSIONS => 1},
  {NAME => 'a', COMPRESSION => 'SNAPPY', VERSIONS => 3},
  SPLITS => ['01|','02|','03|','04|','05|','06|','07|','08|','09|','0a|','0b|','0c|','0d|','0e|','0f|']
```

2. **`t_pain_index`、`t_review_queue` 的 RowKey 不是 salt 开头**（分别是 `pain_code|salt|...`、`batch|rpid`），套用 `01|..0f|` 的 SPLITS 不会按 salt 分区，甚至分布不均。文档“同构、同样 SPLITS”需要修正。建议：
   - `t_pain_index`（cf `i`）：v1 数据量小，可不预分区；或按 `pain_code|` 前缀边界手工切（注意 split 必须按字典序）。
   - `t_review_queue`（cf `q`）：按批次前缀 `20260105|` 等切，或不预分区。
   - 与组长确认后回写 5.5/5.2；C 的后端不依赖分区数（16 路 salt scan 是 A 的 SDK 内部逻辑）。
3. `t_agg` 建议列族 `g`：`VERSIONS => 1`、SNAPPY、BLOOMFILTER ROW（虽然项目未给 DDL）；`t_bv_meta` 列族 `v` 同理；不预分区（单行/低频）。

### 5.2 建议建表清单（核对）

- [ ] `ns_stone:t_comment`：b/a，salt 16 SPLITS，`a` VERSIONS=3
- [ ] `ns_stone:t_dm`：d/a，salt 16 SPLITS
- [ ] `ns_stone:t_pain_index`：i，按确认后的分区策略
- [ ] `ns_stone:t_agg`：g，不分区（或按需）
- [ ] `ns_stone:t_review_queue`：q，按确认后的分区策略
- [ ] `ns_stone:t_bv_meta`：v
- [ ] 管理扩展存储（§4.7）

---

## 6. `HbaseRepository` 方法实现指引（A-4）

入口：`backend/app/repositories/__init__.py` 的 `build_repository(settings)`；`STONE_DATA_MODE=hbase` 会实例化 [`HbaseRepository(settings)`](../backend/app/repositories/hbase_repo.py)。骨架中每个方法有中文 docstring + TODO。接口抽象见 [`base.py`](../backend/app/repositories/base.py)。

推荐两种接入方式（二选一，不要改 C 的服务层/API）：

- **方式 1（最贴文档）**：A 用 Java + 现有 `hbase-sdk` 写一个很薄的内部 HTTP/RPC bridge（把 `scanComments/scanPainEvidence/putAgg/...` 暴露出来），然后 `HbaseRepository` 用 Python `httpx` 调 bridge，完成字段映射。
- **方式 2**：Python 侧直接 `happybase`/Thrift 或 `hbase-rest` 客户端（项目 7.4 的 FastAPI + happybase 建议）。此时 `HbaseRepository` 自己 `import happybase`；注意 Java SDK 固定方法契约仍需保留给其他调用方。

### 6.1 必填方法与返回约定（逐条）

> 方法返回值里出现的 `mid_hash` 只能给服务层做脱敏；不要在日志/异常里输出。所有日期/ctime 保持数值，`date` 由服务层算。

| 方法 | 实现要点 |
|---|---|
| `health()` | 连上 HBase 后返回 `{"ok":True,"mode":"hbase"}`；连不上/未配置返回 `{"ok":False,"mode":"hbase","detail":"..."}`，不要抛 500 到 /health（可降级） |
| `list_videos()/get_video(bv)` | 扫/Get `t_bv_meta`；解析 `v:*`；返回 `{bv,aid,title,desc,pubdate,duration,seed_type,reply_total[,owner_mid_hash]}`；无则 `None` |
| `list_aggregates(bv=None)/get_aggregate(bv,batch)` | 扫 `t_agg`（可按 `bv|` 前缀）；解析 `g:*`，JSON 列 `json.loads`，数值转 int/float，`risk_level_key` 可选（服务层可推导）；缺 publish_status→`pending_review`，缺 trend→`{}`，缺 factors→不要编造（服务层 /machines 会提示补全） |
| `save_aggregate(agg)` | 把 agg 全量字段 Put 回 `t_agg`；`top_defects/factors/trend` JSON 序列化；`publish_status/reviewer/published_at/computed_at/model_version/batch` 全写。可覆盖，但不要丢 `bv/batch` |
| `list_comments(bv,batch)` | **16 路 salt scan**：对 i∈00..0f 扫前缀 `f"{i:02x}|{bv}|{batch}|"`（或 SDK 的 16 路并发归并）；合并 cf_b+cf_a；按 §4.2 扁平化、类型转换、缺省推导；`evidence` 保持 JSON 字符串即可 |
| `list_pain_index(pain_code,bv,batch)` | 对应 SDK `scanPainEvidence(painCode,bv,batch)`；返回 §4.3 行；`pain_code` 可由入参补，`rpid` 从 RowKey 末段解析 |
| `replace_pain_index_for_comment(...)` | 可选但建议：先 Delete 该评论在各 code 下的旧索引行，再 Put `rows`（rows 是扁平 dict `pain_code,bv,batch,rpid,excerpt,conf,score`）。若不想做删除，可暂做 no-op：`get_evidence` 以 t_comment 为准，但直接读 t_pain_index 可能短暂陈旧 |
| `update_comment_ai(bv,batch,rpid,updates)` | `putCommentAI(rowKey, aiCols)` 的 Python 映射；`updates` 的键：`pain_codes(list→逗号串)`、`sentiment`、`conf`、`evidence(JSON str)`、`risk`、`review_reasons(list→逗号串)`、`label_version`、`is_ad(bool→"true"/"false")`、`ad_type`、`shill_score`。只 Put 传入的列（不要动 cf_b）；之后从 `list_comments` 取更新后行返回（或拼出返回值）；不存在返回 `None` |
| `list_review_queue(batch=None,status=None)` | 扫 `t_review_queue`；`batch` 非空可按 `batch|` 前缀；返回 dict 数组：`batch,rpid,bv,content,labels(dict),conf(float),status,reviewer,reasons(list),reviewed_at?,resolution?,...`。`status=all` 不过滤；结果排序建议 batch desc/conf asc（demo repo 已有） |
| `save_review_item(item)` | Put `q:*`（content、labels JSON、conf、status、reviewer、bv、reasons、label_version、reviewed_at、resolution JSON）；注意 RowKey=`batch|rpid` |
| `list_seed_bvs/upsert_seed/delete_seed` | §4.7 存储；返回 `{bv,seed_type,title,enabled}` |
| `list_machine_map/set_machine/delete_machine` | 返回 `{bv: machine}` dict；删除不存在返回 False |
| `list_triggers/add_trigger` | `triggers`: `{id,batch,bvs,status,requested_at,requested_by,note}`；add 返回保存后的对象；触发消费 worker 见 §7.6 |
| `get_guide()` | 读 `config/guide.json`（或表）；返回 `{version,note,items:[{pain_code,status,before_purchase,after_sale,advice}]}` |
| `append_review_audit(entry)` | 追加审计日志；不得写入明文 mid/昵称；demo 存在 fixture 的 `review_audit` 数组 |

### 6.2 扫描性能提示

- 16 路 salt scan 要并发发出再归并（A 的 SDK 职责）；C 的 `list_comments` 调用量：`/report` 不直接扫评论；`/evidence` 每页一次扫当前批评论+索引；`/admin/review` 改判会扫当前批+上一批评论做重算。v1 数据量下可接受；如果慢，A 可让 SDK 提供 `scanComments` 返回行迭代并让 `HbaseRepository` 做字段映射。
- `/machines` 只读 `t_agg`（+ meta/map），不扫评论。
- 建议 A 在 `list_comments` 对 `scan` 设置 caching? 不强求；按验收文档 P95 测。
- `get_evidence` 需要 `list_comments` 全部当前批（用于当前 pain_codes 与楼中楼上下文），这是 C 的实现选择；A 若想优化可后续再加专用行查询，但当前接口契约下请先满足正确性。

---

## 7. 其他待补/集成细节

### 7.1 seed_bv.csv

组长维护的正式白名单建议放 `config/seed_bv.csv`（列 `bv,seed_type,title`，样例 [`config/seed_bv.sample.csv`](../config/seed_bv.sample.csv)）。C 的 `/admin/seed-bvs` 管理的是仓储里的 seed 列表（demo 在 fixture），生产请让 A 的调度器与仓储共用同一份白名单存储；组员不得私自扩量。

### 7.2 `owner_mid_hash` 与 UP 主脱敏

A 的 view 接口元数据里有 `owner.mid`，请在爬虫端做 `owner_mid_hash = SHA256(mid + 项目盐)` 写到 `raw/bv_meta/{batch}.jsonl` 的可选字段（或落 `t_bv_meta.v:owner_mid_hash`）。没有也可以：报告里 `up=null`，页面只是不显示 UP 主，不会 500。

### 7.3 后台发布状态流转（C 已实现，A 需持久化正确）

- B job3 每次重算写 `pending_review`；组长 `/admin` →「结论发布」点发布 → `POST /api/v1/admin/reports/{bv}/{batch}/publish` `{action:"publish"}` → 服务层改 `published` + reviewer + published_at，调 `save_aggregate`。
- 公开 `/api/v1/report/{bv}` 默认 `batch=latest`：取**最新 published 批次**；没有已发布批次时才退回最新批次并隐藏 conclusion/trend、标注未发布。显式 `?batch=pending` 也会隐藏 conclusion/trend。
- 管理员改判/删除误标后：服务层即时重算该 bv×batch（用当前批 + 上一批评论），并把该批 `publish_status` 重置回 `pending_review`；所以改判后要在 P4 重新点发布，前台才会反映新结论。这是有意设计（AI 结论未经重新复核不得继续发布）。
- A 的 `save_aggregate` 必须真的把 `publish_status` 等字段持久化；否则前台看起来发布无效。

### 7.4 管理接口与鉴权

正式 v1 的 7 个接口是：`GET /api/v1/videos`、`GET /api/v1/report/{bv}`、`GET /api/v1/evidence`、`GET /api/v1/machines`、`GET /api/v1/guide`、`GET /api/v1/admin/review-queue`、`POST /api/v1/admin/review`（均在 OpenAPI）。
为了 P4 的“种子 BV 管理 / 批次触发 / 发布开关 / 机型映射”能真正点击，C 额外加了管理扩展接口（`/api/v1/admin/reports`、`/publish`、`/seed-bvs`、`/machine-map`、`/batches/trigger`、`/triggers`、`/health`），见 [`docs/API.md`](API.md)。这些是**待组长确认后回写主文档的新增契约**；不改变 7 个正式接口的路径/参数。
**v1 没有内置管理员鉴权**（文档未要求、demo 用）。生产部署请把 `/admin` 与 `/api/v1/admin/*` 放在内网/反代 BasicAuth/OIDC 后面，见 [`docs/DEPLOYMENT.md`](DEPLOYMENT.md)。

### 7.5 生产管理数据存储建议

把 `seed_bvs/machine_map/triggers/review_audit` 放同一持久存储（JSON 侧车或 HBase 表），要求跨进程/重启不丢。`STONE_STATE_FILE` 只用于 demo 的 JSON repo，不会自动让 `HbaseRepository` 用它；A 可复用 `JsonRepository` 的这部分逻辑或自己实现。`guide` 直接读文件即可。

### 7.6 批次触发消费（A-5）

`POST /api/v1/admin/batches/trigger` 当前只校验白名单、生成 `trigger`（`id=trg-xxxx`、`batch`、`bvs`、`status=queued`、`requested_at`、`requested_by`、`note`）并调用 `repo.add_trigger`；UI 展示 queued。A 需实现 worker：
1. 轮询/消费 `list_triggers` 中 `queued`，标记 running；
2. 按白名单 bvs 调爬虫（严格合规：无登录、频控、风控退避，见文档第四章）；
3. 依次跑 `job1_clean → job2_label → job3_risk → job4_diff`；
4. 加载 HBase 计划写入；
5. 记录 `succeeded/failed` 与 run_report 链接/摘要；
6. 失败不得标记成功，保留日志给组长。
接口方法目前只有 `list_triggers/add_trigger`；A 可在自己的实现里增加 `update_trigger`（属 A 内部，不要求改 C 服务层）。

### 7.7 HBase 环境变量

C 预留 `Settings.data_mode` 读取 `STONE_DATA_MODE`。A 的 `HbaseRepository.__init__(settings)` 自行增加/读取所需 `STONE_HBASE_*`（如 `STONE_HBASE_THRIFT_HOST/PORT`、`STONE_HBASE_REST_URL`、`STONE_HBASE_ZK_QUORUM`、`STONE_HBASE_NAMESPACE=ns_stone`）。不要硬编码主机/密码到仓库；放环境变量/密钥管理。`HbaseRepository` 当前忽略这些、未连接。

---

## 8. A 的验收 / 自测清单

### 8.1 代码/文档验收（B/C 已过）

```powershell
python -m pytest                                  # 当前 51 passed：41 core + 10 backend
python evaluation/evaluate.py --write-report      # 合成基准（非人工验收）
python scripts/compliance_check.py --write-report # 当前通过；生成 docs/COMPLIANCE_REPORT.md
```

> B/C 的 10 个后端集成测试针对 `JsonRepository` + demo fixture，覆盖 7 个正式接口、分页、软广/水军/风险、改判重算、发布/撤回、seed/机型/trigger、状态持久化、SPA、出口脱敏。A 接入 HBase 后请加一份 `HbaseRepository` 的集成测试（或临时把 conftest 的 `make_settings` 改成 `data_mode="hbase"`、把 fixture 数据导入 HBase 后跑通同一组断言）。

### 8.2 A-4 HBase 适配器完成定义（DoD）

- [ ] 7 张核心表 + 管理存储建立；`create_namespace` 成功；SPLITS 符合最终确认布局。
- [ ] 用 `sample_data` 生成的 `hbase_plans/{20260105,20260112}` 成功导入；行列与 §4 一致；`rowkey` 对拍 §1.2 向量通过。
- [ ] `STONE_DATA_MODE=hbase` 启动：`GET /api/v1/health` → `status:"ok","data_mode":"hbase","repository":{"ok":true,"mode":"hbase"}`。
- [ ] 对导入的两个批次，同一个前端页面/接口回放 demo 的预期：`/videos` 4 条、`/report/BV1V20DEMO03`（20260112，中危45，6 个缺陷、trend）、`/report/BV1P10DEMO01` 最新发布态行为、`/evidence` 翻页、`/machines` 4 行、`/guide` 12 条、`/admin` 队列/发布/改判。
- [ ] 在 `/admin` 改判一条 → 该批回到待复核 → `/report` 的 latest 退回旧发布批次或（若无旧发布）隐藏 conclusion/trend；重新发布后恢复；`t_comment.cf_a` 可查、`VERSIONS=3` 历史可查（文档 5.7）。
- [ ] 重跑 `scripts/compliance_check.py` 适配 hbase 数据后通过（或新增 hbase 版检查）：所有出口无完整 mid_hash/敏感键；grep HBase 导出/日志无明文 mid。
- [ ] 文档 5.7 的压测：10 万条写、region 占比、P99、scanComments P95、scanPainEvidence P95；把结果补进验收记录。
- [ ] 触发请求从 `/admin` 入队到 A worker 消费成功；失败可见。
- [ ] 回写项目文档的契约变更（§9），版本号递增。

### 8.3 复现 B 的 Spark 校验（可选，给 A 联调）

```powershell
# 示例环境：JAVA_HOME=JDK17；HADOOP_HOME 下有 winutils.exe/hadoop.dll
# Python 3.12 + pyspark==3.5.10 + tzdata；Windows 建议 local[1]（脚本默认）
python spark/jobs/job1_clean.py --batch 20260105 --raw-root sample_data/raw --output-root build/spark
python spark/jobs/job2_label.py --batch 20260105 --output-root build/spark
python spark/jobs/job3_risk.py  --batch 20260105 --output-root build/spark
python spark/jobs/job4_diff.py  --batch 20260105 --output-root build/spark
# 20260112 同上，job3/job4 自动以 20260105 为 prev
```

本地参考对比命令：`python spark/src/stone_spark/local_pipeline.py --raw-root sample_data/raw --output-root build/demo --fixture backend/fixtures/demo_db.json --pending-latest-bvs "BV1P10DEMO01,BV1G20DEMO02" --now "2026-12-22T10:00:00+08:00"`。B/C 验证时 Spark 输出的 `agg/*.json` 与本地参考在 `risk_score/risk_level/credibility/factors/top_defects/trend` 完全一致。

---

## 9. 需要同步回写主文档的契约变更 / 待确认项（请组长处理）

> 项目文档第九章要求改契约先群同步并回写版本。以下为 B/C 在实现中需要固化/已有笔误的事项，**建议在组会确认后更新主文档 v1.2**；代码已按下列口径实现。

1. **RowKey salt 的 hash 算法未定义**：固定为 `MD5(bv + str(id))` 首字节低 4 位 → 两位小写 hex；`t_dm progress` 10 位零填充；给出 §1.2 对拍向量。
2. **DDL 笔误**：`SPLITS` 位置；`t_pain_index`/`t_review_queue` 的 RowKey 不以 salt 开头，不能套 salt SPLITS（§5.1）。
3. **新增列/字段**（向后兼容，均在实现中写入）：
   - `t_comment b`: `parent`、`rcount`；`a`: `ad_type`、`review_reasons`、`label_version`。
   - `t_agg g`: `factors`、`publish_status`、`reviewer`、`published_at`、`computed_at`、`model_version`、`batch`、`trend_updated_at?`；`risk_level_key`/`sample_insufficient` 由后端推导不落库。
   - `t_review_queue q`: `bv`、`reasons`、`label_version`、`reviewed_at`、`resolution`。
   - raw `bv_meta` 可选 `owner_mid_hash`（C 展示 UP主脱敏需要）。
4. **枚举**：`seed_type = review|unboxing|followup`；`ad_type = promote|deride|guide`；`status = pending_review|published`（聚合）/`pending|accepted|modified|dismissed`（复核）；`t_pain_index.i:score` = 统计权重（1.0/0.2）。
5. **管理扩展接口**：在 7 个 v1 正式接口之外新增 `/admin/reports`（含发布/撤回）、`/admin/seed-bvs`、`/admin/machine-map`、`/admin/batches/trigger`、`/admin/triggers`、`/health`；7 个正式接口路径/参数保持文档。
6. **API 扩展字段**（兼容文档示例）：报告缺陷含 `mention_weighted/rate/weight_tier/weight/severity_key`；报告顶层含 `publish_status/published/risk_level_key/risk_level_hint/valid_n/total_n/sample_insufficient/ai_footer`；证据条目含 `spans/weight/low_weight/like/is_up_reply/sub_replies[].{rpid,user,date,content,like,pain_codes,conf,is_up_reply}`；列表/接口返回 wrapper `{items,total}`（文档示例只给单对象的话以实际 API 为准）。
7. **口径固化（文档未写死的实现细节）**：
   - 情感/否定/疑问规则、水军归一化 `norm(f1)=min(1,单日峰值/20)`、`norm(f4)=min(1,5分钟峰值/10)`；水军 0.5~0.8 复核；软广 v1 短语组合精度优先。
   - 风险分子中水军/软广按 0.2 权重；N=有效样本；痛点提及按（评论, code）去重计一次；`aftersale_ratio` 用三种售后 code 的加权提及和；`followup_worse` 的新增差评率为有效新增样本中 neg 比例；无上期时按 0。
   - severity 归一化分档阈值：`ratio>=0.66 高`、`>=0.33 中`、否则低；`top_defects` 按 `加权提及×权重档` 排序。
   - `OTHER` 无种子关键词，v1 规则无法自动命中（只可能由人工改判标注）；评估报告已明示。
   - job3 需读上一批 labeled 才能算新增差评率；job4 读两批 labeled 写 trend（原文档写“job4 输入两批 ODS”，实现为带标签数据）。
8. **导出形态**：B 的作业输出为「Parquet + HBase Put 计划 JSONL」，而不是直接调用 HBase 客户端写库；计划由 A 加载器落库。若 A 更希望 Spark 直写，可复用 `stone_core.hbase_plans` 的同一结构。
9. **发布状态**：`publish_status` 存于 t_agg.g；改判后重置 pending_review；前端只在 published 时显示 conclusion/trend；报告 /videos 列表使用最新 published 风险摘要。
10. **评估**：`evaluation/annotation_set_200.jsonl` 是合成模板银标（human_reviewed=false），**不是 B4 的 200 条人工标注**；正式验收需三人按 `evaluation/ANNOTATION_GUIDE.md` 从真实评论标注后复验。
11. **待补**：`owner_mid_hash` 的盐值/生成方式由 A 与组长确认；`t_dm` 原始 d: 列由 A 写入；`guide` 审核发布 v1 无后台编辑页（改配置/后续表）。

---

## 10. 联系/文件索引

- 根说明：[`README.md`](../README.md)
- 后端：[`backend/app/main.py`](../backend/app/main.py)、[`backend/app/services.py`](../backend/app/services.py)、[`backend/app/repositories/`](../backend/app/repositories/__init__.py)、[`docs/API.md`](API.md)
- 前端：[`frontend/index.html`](../frontend/index.html)、[`frontend/assets/`](../frontend/assets/app.js)
- 规则/算法：[`spark/README.md`](../spark/README.md)、[`config/pain_dict.txt`](../config/pain_dict.txt)
- 部署/合规：[`docs/DEPLOYMENT.md`](DEPLOYMENT.md)、[`docs/COMPLIANCE_REPORT.md`](COMPLIANCE_REPORT.md)
- 评估：[`evaluation/README.md`](../evaluation/README.md)、[`evaluation/ANNOTATION_GUIDE.md`](../evaluation/ANNOTATION_GUIDE.md)、[`evaluation/TUNING_REPORT.md`](../evaluation/TUNING_REPORT.md)
- 待回写契约汇总：[`docs/CONTRACT_IMPLEMENTATION.md`](CONTRACT_IMPLEMENTATION.md)

有任何字段对不上，以 `stone_core/hbase_plans.py` 写出的计划 + `backend/app/services.py` 的返回构造为准；先对 `sample_data` 跑通，再接真实数据。
