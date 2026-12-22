# REST API 说明（成员 C）

- Base URL：`http://<host>:8000/api/v1`
- 交互式文档：`/docs`（Swagger UI）、`/openapi.json`
- 成功响应均为 `application/json`（UTF-8）；错误统一 `{ "detail": "中文说明", "code": "机器码" }`。
- 入口页面：`/`（报告列表）、`/report/{bv}`、`/machines`、`/guide`、`/admin`（SPA fallback 到 `frontend/index.html`）。

> 字段的完整契约与实现口径见 [`CONTRACT_IMPLEMENTATION.md`](CONTRACT_IMPLEMENTATION.md) 与 [`HANDOFF_MEMBER_A.md`](HANDOFF_MEMBER_A.md)。本文件是使用速查。

## 1. 正式接口（v1，7 个）

### 1.1 `GET /api/v1/videos?seed_type=`

`seed_type` 可选 `review|unboxing|followup`。返回：

```json
{
  "items": [
    {
      "bv": "BV1V20DEMO03", "aid": 900000003,
      "title": "石头V20半年追评：避障翻车与缠毛问题汇总",
      "seed_type": "followup", "seed_type_label": "追评/长期使用/售后踩坑",
      "pubdate": 1755648000, "duration": 918,
      "latest_batch": "20260112", "published_batch": "20260112",
      "pending_review": false,
      "risk_score": 45, "risk_level": "中危", "risk_level_key": "mid",
      "credibility": 0.439, "published": true
    }
  ],
  "total": 4
}
```

### 1.2 `GET /api/v1/report/{bv}?batch=latest`

`batch` 默认 `latest`：取最新 published 批次；没有已发布批次时退回最新批次，但 `published=false` 且 `conclusion=null, trend={}`。显式指定某待复核批次时同样隐藏 conclusion/trend（风险分/缺陷仍可见，用于内部预览）。

```json
{
  "bv": "BV1V20DEMO03", "title": "…", "seed_type": "followup", "seed_type_label": "…",
  "pubdate": 1755648000, "duration": 918, "up": "UP主**12b5",
  "batch": "20260112", "publish_status": "published", "published": true,
  "risk_score": 45, "risk_level": "中危", "risk_level_key": "mid", "risk_level_hint": "关注售后条款",
  "credibility": 0.439, "sample_insufficient": false, "valid_n": 61, "total_n": 83,
  "conclusion": "本视频 61 条有效讨论，负面占比 31.1%；主要痛点：…；建议：…",
  "defects": [
    {"pain_code": "OBSTACLE_FAIL", "name": "避障翻车", "mention": 6,
     "mention_weighted": 6.0, "rate": 0.0984, "weight_tier": "high", "weight": 1.5,
     "severity": "高", "severity_key": "high", "excerpt": "用了两周避障就翻车"}
  ],
  "trend": {
    "OBSTACLE_FAIL": {"prev": 3, "curr": 6, "delta": 3, "direction": "up", "note": "新增差评集中在追评"}
  },
  "computed_at": "2026-12-22T10:00:00+08:00", "published_at": "2026-12-22T08:00:00+08:00",
  "model_version": "risk-v1.1", "ai_footer": "AI 研判，仅供参考，经人工复核后发布"
}
```

错误：未知 BV 404；`batch` 格式非 yyyyMMdd 422 `invalid_batch`；格式合法但批次不存在 404；视频存在但无任何批次 404。

### 1.3 `GET /api/v1/evidence?pain_code=&bv=&batch=latest&cursor=&limit=10`

- 必填 `pain_code`（12 枚举）与 `bv`；`limit` 默认 10，范围 1~50；`cursor` 为上一页响应里的 `next_cursor`。
- 返回 `{pain_code,bv,batch,list,total,limit,next_cursor}`，`next_cursor=null` 表示到底。

```json
{
  "pain_code": "HAIR_TANGLE", "bv": "BV1V20DEMO03", "batch": "20260112",
  "list": [
    {
      "rpid": "7300000000000065", "user": "用户**f4a4", "date": "2026-01-08", "ctime": 1767852000,
      "content": "追评:剪毛剪烦了,滚刷缠得更多了", "highlight": "剪毛剪烦了",
      "spans": [{"start": 3, "end": 5, "text": "剪毛"}],
      "pain_codes": ["HAIR_TANGLE"], "conf": 0.85, "weight": 1.0, "low_weight": false,
      "like": 20, "reply_type": "main", "is_up_reply": false,
      "sub_replies": [{"rpid": "…", "user": "用户**…", "date": "…", "content": "…", "like": 3,
                       "pain_codes": [], "conf": 0.6, "is_up_reply": false}]
    }
  ],
  "total": 4, "limit": 10, "next_cursor": null
}
```

错误：未知/非法 pain_code 422；非法 limit 422；无效 cursor 422；未知 bv 404。

### 1.4 `GET /api/v1/machines`

```json
{
  "items": [
    {
      "machine": "V20", "video_count": 1, "bv_list": ["BV1V20DEMO03"],
      "risk_score": 45, "risk_level": "中危", "risk_level_key": "mid", "risk_level_hint": "关注售后条款",
      "credibility": 0.439, "sample_insufficient": false,
      "top_defects": [
        {"pain_code": "OBSTACLE_FAIL", "name": "避障翻车", "mention": 6, "mention_weighted": 6.0,
         "rate": 0.0984, "weight_tier": "high", "severity": "高", "severity_key": "high"}
      ],
      "defect_count": 6, "after_sale_summary": "售后类加权提及密度 4.9%，主要涉及售后扯皮。",
      "valid_n": 61, "total_n": 83
    }
  ],
  "total": 1
}
```

按 `risk_score` 降序；只统计有 `BV→机型` 映射且存在已发布批次的视频。缺失 `t_agg.g:factors` 时 503（提示 A 补全）。

### 1.5 `GET /api/v1/guide?pain_code=`

仅返回 `status=="published"` 的指南条目。

```json
{
  "version": "v1.1-demo", "note": "…",
  "items": [
    {"pain_code": "OBSTACLE_FAIL", "name": "避障翻车", "weight_tier": "high",
     "before_purchase": ["…"], "after_sale": ["…"], "advice": "…",
     "evidence_bvs": [{"bv": "BV1V20DEMO03", "title": "…", "batch": "20260112"}], "status": "published"}
  ],
  "total": 1
}
```

### 1.6 `GET /api/v1/admin/review-queue?batch=&status=pending`

`status` 默认 `pending`，可为 `pending|accepted|modified|dismissed|all`；`batch` 可选 yyyyMMdd。返回 `{items,total}`，每项：

```json
{
  "batch": "20260112", "rpid": "7300000000000058", "bv": "BV1V20DEMO03",
  "content": "会不会缠毛啊?家里两只猫有点担心",
  "labels": {"pain_codes": [], "sentiment": "neutral", "is_ad": false, "ad_type": null,
             "shill_score": 0.0, "conf": 0.5, "weight": 1.0, "reasons": ["low_conf"]},
  "conf": 0.5, "status": "pending", "reviewer": "", "reasons": ["low_conf"]
}
```

处理后的项还带 `reviewed_at`, `reviewer`, `resolution`。

### 1.7 `POST /api/v1/admin/review`

请求体：

```json
{"rpid": "7300000000000058", "action": "override", "pain_code": "HAIR_TANGLE", "batch": "20260112", "reviewer": "组长"}
```

- `action`：`accept`（采纳 AI 标签，不改评论标签）/`override`（改判为单个 `pain_code`，或 `pain_code:"NONE"` 清空）/`delete`（删除误标：清空该条 `pain_codes`、原评论和评论行保留）。
- `batch`、`reviewer` 可省略；`reviewer` 默认 `admin`。未指定 batch 时按 rpid 找最新 pending 项。
- `override`/`delete` 会即时重算该 bv×batch 的聚合（当前 + 上一批 labeled），把该批 `publish_status` 重置 `pending_review`；需在后台重新发布。
- 校验失败/重复处理：422 / 409；不存在：404。

响应示例：

```json
{"ok": true, "rpid": "7300000000000058", "batch": "20260112", "bv": "BV1V20DEMO03",
 "action": "override", "queue_status": "modified", "pain_codes": ["HAIR_TANGLE"],
 "reviewer": "组长", "reviewed_at": "2026-12-22T10:30:00+08:00",
 "recomputed": true, "publish_status": "pending_review", "message": "已改判并即时重算聚合（需重新发布后前端可见）"}
```

## 2. 管理扩展接口（P4 需要；详见契约文档 §3.1）

| 方法 | 路径 | 说明 |
|---|---|---|
| GET | `/api/v1/health` | 健康状态，含 `data_mode` |
| GET | `/api/v1/admin/reports?bv=&status=all` | 后台全部聚合批次（含结论/趋势，仅后台使用） |
| POST | `/api/v1/admin/reports/{bv}/{batch}/publish` | `{"action":"publish"|"unpublish","reviewer":"组长"}` |
| GET/POST | `/api/v1/admin/seed-bvs` | 查看 / 新增更新种子 BV |
| DELETE | `/api/v1/admin/seed-bvs/{bv}` | 移除种子 BV |
| GET | `/api/v1/admin/machine-map` | 视频列表与映射 |
| PUT/DELETE | `/api/v1/admin/machine-map/{bv}` | 保存 / 删除映射 |
| POST | `/api/v1/admin/batches/trigger` | `{"batch":"20260119","bvs":["BV1…"]}` 入队（A worker 消费） |
| GET | `/api/v1/admin/triggers` | 最近触发请求 |

## 3. curl 示例

```bash
curl http://127.0.0.1:8000/api/v1/videos
curl http://127.0.0.1:8000/api/v1/report/BV1V20DEMO03
curl "http://127.0.0.1:8000/api/v1/evidence?pain_code=OBSTACLE_FAIL&bv=BV1V20DEMO03&limit=2"
curl http://127.0.0.1:8000/api/v1/machines
curl http://127.0.0.1:8000/api/v1/guide
curl "http://127.0.0.1:8000/api/v1/admin/review-queue?status=pending&batch=20260112"
curl -X POST http://127.0.0.1:8000/api/v1/admin/review -H "Content-Type: application/json" \
  -d '{"rpid":"7300000000000058","batch":"20260112","action":"override","pain_code":"HAIR_TANGLE","reviewer":"组长"}'
curl -X POST http://127.0.0.1:8000/api/v1/admin/reports/BV1P10DEMO01/20260112/publish \
  -H "Content-Type: application/json" -d '{"action":"publish","reviewer":"组长"}'
```

> 管理接口 v1 无鉴权；生产请用反向代理保护 `/admin` 与 `/api/v1/admin/*`，详见 [`DEPLOYMENT.md`](DEPLOYMENT.md)。
