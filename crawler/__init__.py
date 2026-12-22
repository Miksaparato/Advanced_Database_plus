"""成员A · 采集（A-1）：真实 B 站评论区/楼中楼/弹幕抓取，落盘 raw/{comment,danmaku,bv_meta}。

遵守项目文档第四章与 docs/HANDOFF_MEMBER_A.md §2：
- 无登录态、频控、风控退避；mid 只存 SHA256(mid+盐)，location 只留省级；
- seed_type 枚举固定为 review|unboxing|followup；
- raw/bv_meta/{batch}.jsonl 额外输出可选 owner_mid_hash（供 P1 展示「UP主（脱敏）」）。
"""
