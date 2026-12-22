# 契约实现与待回写清单（B/C 实现依据）

> 主契约来源：[`doc/B站石头扫地机器人评论区售后痛点与避坑研判-项目开发文档 (1).md`](../doc/B站石头扫地机器人评论区售后痛点与避坑研判-项目开发文档%20%281%29.md)（v1.1）。
> 本文件记录 B/C 在不改主文档原文的前提下，为了代码可落地而**固化下来的实现细节**与**建议回写项**。任何与主文档不一致处，以本文件 + 代码为当前实现，由组长在组会后同步回写并升版本。A 的实施细节见 [`HANDOFF_MEMBER_A.md`](HANDOFF_MEMBER_A.md)。

## 1. 范围与分工落地

- **成员 B**：`stone_core`（纯规则内核）+ `spark/jobs/job1..job4` + `spark/src/stone_spark/local_pipeline.py` + `config/pain_dict.txt` + 评估集/报告。
- **成员 C**：`backend/` FastAPI（7 个正式接口 + 管理扩展）+ `frontend/` 无构建 Vue3 页面（报告列表 P0、P1/P2/P3/P4）+ 部署/合规自检。
- **成员 A（待补）**：采集 raw、HBase 建表/落库、`HbaseRepository`、批次触发消费。见交接文档。
- 工作区外工具（venv、PySpark、JDK/Hadoop winutils、Playwright、截图、本地输出）均放在仓库之外，未提交；仓库只保留源码、配置、合成样例和预生成 demo fixture。

## 2. 数据流实现

```
raw（A） → job1_clean → ODS Parquet（batch 分区） + t_comment.cf_b Put 计划
ODS → job2_label → labeled，t_comment.cf_a + t_pain_index + t_review_queue + t_dm.cf_a Put 计划
labeled（当前+上一批） → job3_risk → agg JSON + t_agg 初始计划（pending_review）
labeled（两批） → job4_diff → diffs JSON + t_agg.trend 计划
A 加载计划 → HBase → HbaseRepository → C 服务层 → REST → 前端
```

- B 作业不直接连 HBase/SDK：统一生成 `{table,row_key,cells}` JSONL（见 [`spark/README.md`](../spark/README.md) 与交接文档 §3）。A 的加载器/Spark 写入通道消费。
- `job3` 为了算 `followup_worse` 的跨批次新增差评率，会读上一批带标签输出（`labeled/comment/batch=prev`）；`job4` 读两批 `labeled` 写 trend。主文档表 6.1 的“job4 输入两批 ODS”按“带标签数据”实现，因为 trend 需要 pain_code/情感标签。
- 无上一批时：`new_bad_rate=0`，job4 的 trend note=`首次研判，无上期基线`，每个当前 code `prev=0`。
- 前端基于 mock/本地 fixture 开发，完全不需要等 A；fixture 由 `spark/src/stone_spark/local_pipeline.py` 从合成 raw 运行同一套 `stone_core` 函数生成，并用 `--pending-latest-bvs` 模拟两种发布状态。

## 3. 正式接口（v1，共 7 个）

| 方法 | 路径 | 参数 | 实现/返回要点 |
|---|---|---|---|
| GET | `/api/v1/videos` | `seed_type?` | `{items,total}`；每项：`bv,aid,title,seed_type,seed_type_label,pubdate,duration,latest_batch,published_batch,pending_review,risk_score,risk_level,risk_level_key,credibility,published`；风险摘要取最新 published 批次；按 risk 降序（无风险排后） |
| GET | `/api/v1/report/{bv}` | `batch=latest?` | 返回见 §4.1；`latest` 取最新 published，无 published 退回最新批次但 `conclusion=null,trend={}`、`published=false`；显式 `batch=yyyyMMdd` 同理隐藏未发布的 conclusion/trend |
| GET | `/api/v1/evidence` | `pain_code*,bv*,batch=latest?,cursor?,limit=10?` | 返回见 §4.2；cursor 为 base64url JSON `{c:ctime,r:rpid}` 的 keyset 分页；limit 1~50，超限 422 `invalid_limit`；cursor 无效 422 `invalid_cursor`；按 `(ctime,rpid)` 降序 |
| GET | `/api/v1/machines` | - | `{items,total}`；按 risk 降序；只统计机型映射中且有最新 published 的 BV；机型风险用 `factors` 计数相加后按同一公式重算；返回 `{machine,video_count,bv_list,risk_score,risk_level,risk_level_key,risk_level_hint,credibility,sample_insufficient,top_defects,defect_count,after_sale_summary,valid_n,total_n}`；`top_defects` 最多 3，`severity` 为合并后的归一化档 |
| GET | `/api/v1/guide` | `pain_code?` | `{version,note,items,total}`；仅返回 `status=="published"`；每条 `{pain_code,name,weight_tier,before_purchase[],after_sale[],advice,evidence_bvs:[{bv,title,batch}],status}`；`evidence_bvs` 来自最新 published 批次且该 code 的 `mention_weighted>0` 的视频 |
| GET | `/api/v1/admin/review-queue` | `batch?,status=pending` | `{items,total}`；status ∈ `pending|accepted|modified|dismissed|all`；batch 格式 yyyyMMdd；item 见 §4.3；排序 batch desc/conf asc（由仓储给出，服务不重排） |
| POST | `/api/v1/admin/review` | `{rpid,action,pain_code?,batch?,reviewer?}` | `action` ∈ `accept|override|delete`；`override` 必填 `pain_code`（12 code 之一或 `NONE` 清空）；`batch` 可省略（按 rpid 在所有队列中取最新 pending）；成功返回 `{ok,rpid,batch,bv,action,queue_status,pain_codes,reviewer,reviewed_at,recomputed,publish_status,message}`；非 pending 再处理 409；不存在 404；参数错 422 |

错误统一：`{detail: string, code: string}`（422 也转成 detail 字符串）。未知 API 路径返回 404 JSON，不回退 index。空/非法参数用 422，未知资源用 404，冲突用 409，HBase 未实现用 503。

### 3.1 管理扩展接口（非 v1 七接口，为完成 P4 而加）

| 方法 | 路径 | 说明 |
|---|---|---|
| GET | `/api/v1/health` | 健康检查；返回 `status:ok|degraded, app,version,data_mode,repository` |
| GET | `/api/v1/admin/reports` | 全部批次聚合（后台预览/发布）；query `bv?,status=all`；每项含 t_agg 全字段 + `title,seed_type,risk_level_key` |
| POST | `/api/v1/admin/reports/{bv}/{batch}/publish` | `{action:"publish"\|"unpublish",reviewer?}`；publish 置 `published`，unpublish 回到 `pending_review` 并清 reviewer/published_at；返回 `{ok,bv,batch,action,publish_status,reviewer,published_at,message}` |
| GET | `/api/v1/admin/seed-bvs` | `{items:[{bv,seed_type,title,enabled}],total}` |
| POST | `/api/v1/admin/seed-bvs` | `{bv,seed_type,title?,enabled?}`；BV 正则 `^BV1[0-9A-Za-z]{9}$`，seed_type ∈ 三个枚举；返回 `{ok,item}` |
| DELETE | `/api/v1/admin/seed-bvs/{bv}` | `{ok,deleted:true,bv}`；不存在 404 |
| GET | `/api/v1/admin/machine-map` | `{items:[{bv,title,machine,mapped}],total}`（所有已知视频，含未映射） |
| PUT | `/api/v1/admin/machine-map/{bv}` | `{machine}` 非空 ≤60；视频不存在 404；返回 `{ok,bv,machine}` |
| DELETE | `/api/v1/admin/machine-map/{bv}` | 不存在 404 |
| POST | `/api/v1/admin/batches/trigger` | `{batch?,bvs?,requested_by?}`；batch 缺省为今天（Asia/Shanghai），格式 yyyyMMdd；bvs 只能是启用中的 seed 白名单 BV（否则 422 `outside_whitelist`）；生成 queued trigger，返回 `{ok,trigger,message}` |
| GET | `/api/v1/admin/triggers` | 最近 50 条触发记录 `{items,total}`（新→旧） |

**待组长确认**：把上述 extension 写进主文档下一版（尤其发布开关、种子管理、批次触发、机型映射在 P4 需要按钮但 v1 表未列接口）。如果组长坚持“只保留 7 个接口”，P4 的这几块会失去后端入口，需要另行讨论。

## 4. API 响应字段扩展（相对项目文档示例向后兼容）

### 4.1 `/report/{bv}` 顶层额外字段

`publish_status,published,seed_type_label,up,risk_level_hint,valid_n,total_n,sample_insufficient,computed_at,published_at,model_version,ai_footer`；`defects[]` 额外 `mention_weighted,rate,weight_tier,weight,severity_key`；`trend[code]` 除 `prev,curr,note` 外有 `delta,direction(up|down|flat)`。`conclusion` 未发布为 `null`；`trend` 未发布为 `{}`；`published_at` 未发布为 `null`；原始 `risk_score/risk_level/credibility` 按文档。

- `risk_level_key` = `high|mid|low`；`risk_level` = `高危|中危|低危`；`credibility` 0~1 三位小数；`sample_insufficient = credibility < 0.3`。
- `valid_n/total_n` 来自 `factors`（不是 view.stat.reply 互动数字；不展示播放/点赞/评论分母）。
- `ai_footer` 固定 `AI 研判，仅供参考，经人工复核后发布`；页面 header 与 footer 也固定展示。

### 4.2 `/evidence` 响应

`{pain_code,bv,batch,list,total,limit,next_cursor}`；item：
`rpid(str),user("用户**xxxx"),date("YYYY-MM-DD"),ctime,content,highlight,spans:[{start,end,text}],pain_codes:[...],conf,weight,low_weight,like,reply_type,is_up_reply,sub_replies:[{rpid,user,date,content,like,pain_codes,conf,is_up_reply}]`
- `highlight` = 该 code 的证据摘录（fallback index.excerpt 或 content 前 80 字）；`spans` 可直接用于原文高亮（前端 MarkText 不使用 v-html）。
- `sub_replies`：当前批次 `reply_type=="sub"` 且 root 或 parent 等于主评 rpid，按 ctime↑；用户同样脱敏。
- 证据条目包含低权重（水军/软广 0.2）评论并标 `low_weight=true,weight=0.2`，符合“证据链完整保留、统计权重 0.2”。当前 demo 合成数据的水军/软广文本无负面痛点词，因此 fixture 中暂无低权重证据行；`stone_core` 单测覆盖了该逻辑。
- 当前实现 `get_evidence` 以 t_comment 的当前 `pain_codes` 为准过滤（再用 t_pain_index 补摘录），保证人工改判后立即正确；A 的适配器可不强依赖索引清理。

### 4.3 复核队列 item

`{batch,rpid,bv,content,labels:{pain_codes,sentiment,is_ad,ad_type,shill_score,conf,weight,reasons?},conf,status,reviewer,reasons,reviewed_at?,resolution?:{action,pain_code,resulting_pain_codes,publish_status?}}`。`labels` 为 AI 原始标签（改判后队列项保留原始值 + `resolution`，便于审计；t_comment 已更新为人工标签）。

### 4.4 `POST /admin/review` 行为

- `accept`：队列 `pending→accepted`，不改 t_comment；`recomputed=false`，保存 reviewer/reviewed_at/resolution。
- `override`（code / NONE）：更新 t_comment.cf_a 的 `pain_codes,evidence,conf=1.0,sentiment（新 code 时置 neg）,risk,review_reasons=[],label_version=manual-v1`；同步 t_pain_index 行；立即重算该 bv×batch（当前+上一批）的 t_agg 并把 `publish_status` 重置 `pending_review`、清空 reviewer/published_at；队列→`modified`；`recomputed=true`。
- `delete`（删除误标）：清空该条 `pain_codes/evidence`、`label_version=manual-v1`、`review_reasons=[]`、`conf=1.0`（不改原评论原文，不删评论行）；同样重算聚合并回 `pending_review`；队列→`dismissed`；`recomputed=true`。
- 任一 action 追加审计（fixture `review_audit`），含 ts、bv、batch、rpid、action、pain_code、resulting_pain_codes、reviewer，无 mid_hash。
- 首次 `override` 若评论原 sentiment 不是 neg，会设为 neg（见代码）——这是为了让人工标签真正进入缺陷/负面统计。`delete` 保留原 sentiment。

## 5. 算法口径明细（主文档未写死的实现选择）

| 项 | 实现 |
|---|---|
| 权重档 | high=1.5 / mid=1.0 / low=0.5；`OTHER` low |
| 规范化 | NFKC；OpenCC TSCharacters 首值单字繁→简（vendored，Apache-2.0）；Unicode 与 B站常见方括号表情→`[EMOJI]`；连续同标点折叠；空白归一；≤500 |
| 去噪 | `empty_content/pure_emoji_symbol/short_noise(有效字数≤4且未命中任何痛点词)/missing_key/missing_mid_hash/invalid_*` 计数；注释“≤4字”按去掉标点 emoji 后的有效字数 |
| 情感 | 最长词正向/负向词典 + 否定翻转（前缀 8 字、同句尾部；排除“非常/特别/不过/不错/A不A问句”等） + 程度倍率（1.25/0.7） + 否定倍率 0.65 + 疑问/假设权重 0.15 + 混合惩罚；无词典中性 baseline conf=0.6（疑问句 0.5），混合/极弱 <0.6 送复核 |
| 痛点计缺陷 | 必须最终 sentiment=neg，且命中未被否定/非假设；证据 span start/end 指向规范化后 content；同一评论多 code 可同时命中；`OTHER` 无关键词不可由规则产生 |
| 软广 | 正则短语组合（精确率优先，非单关键词）：guide/promote/deride；`is_ad=true` 必写复核队列 reason `ad_review`；`weight=0.2` |
| 水军 | 按当前批 mid_hash 聚合 f1~f4；`norm(f1)=min(1,max_daily/20)`；f2=与其他用户 simhash≤3 的评论占比（4×16bit band 自连接 + 汉明校验）；f3=同用户同文案跨 bv 复用占比；`norm(f4)=min(1,max_5min/10)`；公式/阈值按主文档；`weight=0.2`；simhash 特征=汉字单字+字母数字词 blake2b64 加权 |
| 有效 N | N = total − 并集(水军 shill_score≥0.8, 软广 is_ad)；权重 1.0 或 0.2 |
| 风险 | 公式按主文档；加权提及 = Σweight（每个 (comment,code) 一次）；neg_rate 只用有效样本；aftersale_ratio/pain_density 分子包含水军/软广 0.2 权重；无 N 时比率 0、credibility 0、conclusion 走无样本模板；risk_score 整数四舍五入（Python round） |
| 追评恶化 | `sub_neg_rate`=有效楼中楼中负面占比；`new_bad_rate`=当前批有效新增（rpid 不在上一批）中负面占比；`followup_worse=max`；无分母→0；同一 batch 的楼中楼计数包含在 total/N 里，但 sub_neg_rate 单独分母为有效 sub 数 |
| credibility | `(N/total) * min(1, log10(N+1)/3)`；<0.3 警示；N 很大时接近有效样本占比 |
| 严重度 | `severity_raw=mention_weighted*权重档` 降序；相对最大值 `ratio=raw/max_raw`；≥0.66 高 / ≥0.33 中 / 否则低；<0.33 低；`mention` 为整数四舍五入显示，`mention_weighted` 为精确值；`rate=mention_weighted/N` |
| conclusion | 有效样本N + 负面占比1位小数 + TOP3名称 + 售后相关加权提及数取整 + 最具代表性售后缺陷摘句(取top_defects中首个售后code，excerpt截64字) + 最高缺陷对应 guide.advice；无 defect 时回落默认建议 |
| trend | 按 code 记 prev/curr=round(加权提及)；上期 None 为首批；上升 note 依据当前批新增有效负面评论的 main/sub 数；详见 spark/README §4.6 |
| 机型聚合 | 后端把最新 published 的各 BV factors 计数相加后按同一 risk 公式重算，不平均分数；售后摘要=加权提及密度+主要售后 code 名；不展示互动统计 |
| 发布状态机 | 聚合 `pending_review|published`；改判/删除重置 pending；公开 latest 取最新 published（没有才退回最新 pending 并隐藏 conclusion/trend） |
| 数据源 | 只读 A 产出的 raw/ODS 白名单数据；不抓站、不登录、不扩量 |

## 6. 需回写主文档 / 组长确认项（简表）

> 完整版见 [`HANDOFF_MEMBER_A.md`](HANDOFF_MEMBER_A.md) §9。

1. RowKey salt 的 MD5 公式 + `t_dm` progress 10 位零填充 + 对拍向量。
2. DDL 的 SPLITS 语法；t_pain_index/t_review_queue 的 SPLITS 不应按 salt。
3. t_comment b: parent/rcount；a: ad_type/review_reasons/label_version；t_agg g: factors/publish_status/reviewer/published_at/computed_at/model_version/batch/trend_updated_at？；t_review_queue q: bv/reasons/label_version/reviewed_at/resolution；raw bv_meta 可选 owner_mid_hash。
4. 枚举：seed_type、ad_type、status、t_pain_index.score 含义。
5. 管理扩展接口 7 项（P4 功能需要）；7 个 v1 接口保持不变。
6. API 响应字段扩展（wrapper/defect/evidence/报告额外字段）。
7. 算法口径固化：情感/否定、水军归一阈值、风险分子权重、followup_worse、severity 分档、OTHER 限制、job3/job4 读带标签数据、导出去向为 Put 计划。
8. 评估集：合成银标不是 B4 人工评估；人工 200 条仍待三人完成。

## 7. 未完成 / 非 B/C 责任范围

- 成员 A：真实爬虫、原始数据、HBase 建表/写入、HbaseRepository、批次触发消费、生产压测。
- B4：200 条真实人工标注仍未完成；已提供合成基准、工作表、指南和评估脚本。
- 组长：审核并发布真实 conclusion/trend、维护 seed_bv 白名单、guide 内容审核、回写主文档版本。
- 部署：Dockerfile/compose 已提供并做静态语法校验，但本机 Docker daemon 未运行，**未实际构建镜像**；需在有 Docker 的环境执行一次 `docker compose up --build` 验证。
