# 合规自检报告（C4）

- 检查时间：2026-12-22T09:43:12+08:00
- 结果：**合规自检通过**
- 运行：`python scripts/compliance_check.py --write-report`

## 检查项

- [x] 前端源码不含 `mid_hash` / `owner_mid_hash` / `nickname` 字段名或示例值
- [x] 前端不使用 `v-html`，证据高亮通过 MarkText 组件转义渲染
- [x] 全站不引用图表库、不使用 canvas 图表（报告型页面）
- [x] 前端资源全部本地加载（vendored Vue），无外部脚本/样式
- [x] 7 个 v1 正式接口均在 OpenAPI 中
- [x] 所有公开/管理 GET 响应出口不含禁用键、不含 64 位十六进制哈希、不含 fixture 中的完整 mid_hash
- [x] 报告固定返回 `AI 研判，仅供参考，经人工复核后发布`

## 接口抽查记录

- OpenAPI 含 7 个正式接口 + 管理扩展：共 16 个路径
- GET /api/v1/videos → 200，出口字段脱敏通过
- GET /api/v1/videos?seed_type=followup → 200，出口字段脱敏通过
- GET /api/v1/report/BV1V20DEMO03 → 200，出口字段脱敏通过
- GET /api/v1/report/BV1P10DEMO01 → 200，出口字段脱敏通过
- GET /api/v1/report/BV1P10DEMO01?batch=20260112 → 200，出口字段脱敏通过
- GET /api/v1/evidence?pain_code=AFTERSALE_DISPUTE&bv=BV1P10DEMO01&limit=50 → 200，出口字段脱敏通过
- GET /api/v1/evidence?pain_code=OBSTACLE_FAIL&bv=BV1V20DEMO03&limit=50 → 200，出口字段脱敏通过
- GET /api/v1/machines → 200，出口字段脱敏通过
- GET /api/v1/guide → 200，出口字段脱敏通过
- GET /api/v1/admin/review-queue?status=all → 200，出口字段脱敏通过
- GET /api/v1/admin/reports → 200，出口字段脱敏通过
- GET /api/v1/admin/seed-bvs → 200，出口字段脱敏通过
- GET /api/v1/admin/machine-map → 200，出口字段脱敏通过
- GET /api/v1/admin/triggers → 200，出口字段脱敏通过
- GET /api/v1/health → 200，出口字段脱敏通过

## 说明与边界

- 本脚本检查 demo fixture 服务；接入 HBase 后需要把 `STONE_DATA_MODE=hbase` 配置起来再跑同一脚本（需要 A 先实现 HBaseRepository）。
- 前端不含明文 mid/昵称/城市：爬虫端只产出 `mid_hash`，HBase 不存昵称明文，接口只输出 `用户**xxxx`。
- 管理接口 v1 无鉴权，属于演示范围；部署时应放在内网或反向代理后面（见 `docs/DEPLOYMENT.md`）。
- 仅检查静态源码与接口响应，不等同于渗透测试或第三方隐私合规审计。
