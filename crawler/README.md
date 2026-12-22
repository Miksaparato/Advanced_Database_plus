# 成员A · 采集（A-1）

真实 B 站评论区/楼中楼/弹幕抓取，落盘 `raw/{comment,danmaku,bv_meta}`，供成员 B 的 Spark 作业消费。
与 [docs/HANDOFF_MEMBER_A.md](../docs/HANDOFF_MEMBER_A.md) §2 对齐。

## 模块

| 文件 | 职责 |
|---|---|
| `config.py` | 频控/风控/脱敏盐/接口常量；seed_type 归一化 |
| `wbi.py` | wbi 签名（置换表 64→32 → md5），30 分钟缓存刷新 |
| `http_client.py` | 无登录态 Session + 频控 + 指数退避 + 风控状态机 |
| `schema.py` | 输出 JSONL 字段构造（对齐 §2，含 `owner_mid_hash`） |
| `comments.py` | 主评论（mode=3 + pagination_str）+ 楼中楼（pn 翻页） |
| `danmaku.py` | 弹幕 seg.so 分段全抓 + protobuf 解析 |
| `dm_pb.py` | 最小 protobuf 解码器 |
| `run_report.py` | run_report（成功/失败/风控/耗时/水位） |
| `main.py` | CLI 入口 |

## 运行

```bash
pip install -r crawler/requirements.txt
export STONE_MID_SALT="<项目盐，与组长确认>"   # 红线：勿提交明文
python -m crawler --bv-file config/seed_bv.csv --batch 20260105 --task all
```

输出：
```
raw/bv_meta/{batch}.jsonl
raw/comment/{batch}/{bv}.jsonl
raw/danmaku/{batch}/{bv}.jsonl
raw/run_report/{task}_{batch}[_{bv}].json
```

## 自测（无网络）

```bash
python -m pytest tests/crawler -q
```

## 红线

- 无登录态、单 IP ≥2s + 抖动、风控 10min/1h/停。
- `mid_hash = SHA256(mid + 盐)`，明文 mid 不落盘不进日志；location 只留省级；不抓用户主页。
- 触发验证码即当日终止。
