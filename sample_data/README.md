# Synthetic sample data (fictional)

本目录由 `scripts/build_sample_data.py` 生成，全部 BV(aid)/用户哈希/评论均为虚构，只用于成员 B/C 在成员 A 的真实爬虫样例到位前开发和回归，不包含任何真实用户信息。

- `raw/comment/{batch}/{bv}.jsonl`：评论与楼中楼（cumulative snapshot，跨批次保留旧 rpid）
- `raw/danmaku/{batch}/{bv}.jsonl`：弹幕
- `raw/bv_meta/{batch}.jsonl`：视频元数据
