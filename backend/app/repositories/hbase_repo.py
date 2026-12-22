"""成员 A 待补：HBase 仓储适配器骨架。

当前仅定义接口与 TODO，不会连接数据库；`STONE_DATA_MODE=hbase` 时会启动但相关接口返回 503。
实现所需的表结构、RowKey、返回字段、SDK 方法映射与验收步骤见：
    docs/HANDOFF_MEMBER_A.md  （必读）
"""
from __future__ import annotations

from typing import Any

from ..errors import ServiceUnavailableError
from .base import StoneRepository

_TODO_MESSAGE = (
    "HBaseRepository 尚未由成员 A 实现：请按 docs/HANDOFF_MEMBER_A.md 接入 hbase-sdk / happybase 后重试。"
)


class HbaseRepository(StoneRepository):
    mode = "hbase"

    def __init__(self, settings: Any) -> None:
        # TODO(A): 读取 STONE_HBASE_* 配置，建立 HBase Thrift / REST / hbase-sdk bridge 连接。
        # 建议把连接放在这里（或在首次访问时懒加载）；不要在此模块写明文 mid/昵称日志。
        self.settings = settings
        self._connection = None

    def health(self) -> dict[str, Any]:
        return {"ok": False, "mode": self.mode, "detail": _TODO_MESSAGE}

    def _todo(self, method_name: str) -> None:
        raise ServiceUnavailableError(f"{_TODO_MESSAGE}（未实现方法：{method_name}）")

    # ---- t_bv_meta ----
    def list_videos(self) -> list[dict[str, Any]]:
        """TODO(A): scan ns_stone:t_bv_meta；RowKey=bv，列族 v:
        v:aid,title,desc,pubdate,duration,seed_type,reply_total（可选 v:owner_mid_hash）。
        """
        self._todo("list_videos")

    def get_video(self, bv: str) -> dict[str, Any] | None:
        """TODO(A): t_bv_meta Get(rowkey=bv)，不存在返回 None。"""
        self._todo("get_video")

    # ---- t_agg ----
    def list_aggregates(self, bv: str | None = None) -> list[dict[str, Any]]:
        """TODO(A): scan ns_stone:t_agg；RowKey=bv|batch（不分 salt）。
        解析 g:top_defects/g:factors/g:trend JSON；risk_score→int，credibility→float；
        缺 publish_status 的旧行按 pending_review 处理（未发布）。
        每个返回 dict 至少含 bv,batch,risk_score,risk_level,risk_level_key?,credibility,
        conclusion,top_defects(list),factors(dict),trend(dict),publish_status,reviewer,
        published_at,computed_at,model_version,trend_updated_at?。
        risk_level_key/sample_insufficient 可由服务层推导；factors 缺失请先回填，否则 /machines 无法合并。
        """
        self._todo("list_aggregates")

    def get_aggregate(self, bv: str, batch: str) -> dict[str, Any] | None:
        """TODO(A): t_agg Get(bv|batch)，字段解析同上。"""
        self._todo("get_aggregate")

    def save_aggregate(self, agg: dict[str, Any]) -> None:
        """TODO(A): t_agg Put(rowkey=bv|batch)，写 g:risk_score,risk_level,credibility,conclusion,
        top_defects(json),factors(json),trend(json),publish_status,reviewer,published_at,
        computed_at,model_version,batch。仅更新传入 dict 包含的列或全量覆盖均可。
        """
        self._todo("save_aggregate")

    # ---- t_comment / t_pain_index ----
    def list_comments(self, bv: str, batch: str) -> list[dict[str, Any]]:
        """TODO(A): 16 路 salt scan：prefix = salt_i|bv|batch（i=00..0f），服务端归并。
        每行合并 cf_b + cf_a 为扁平 dict：
          bv,batch,rpid（从 RowKey 解析）, parent,root,reply_type,mid_hash,ctime,like,content,
          location,rcount,is_up_reply（cf_b，布尔转 bool，数字转 int）
          sentiment,conf(float),pain_codes(list[str],由逗号分隔切分),evidence(str JSON),
          is_ad(bool),ad_type,ad_confidence?,shill_score(float),shill_flag?,shill_suspect?,
          risk(float),weight(float),invalid(bool),review_reasons(list[str]),label_version。
          cf_a 缺失/为空时给安全默认：sentiment="neutral", conf=0.0, pain_codes=[],
          evidence="[]", is_ad=False, shill_score=0.0, weight=1.0, invalid=False, risk=0.0。
        注意：mid_hash 只能用于服务层脱敏，绝不能原样返回 API。
        """
        self._todo("list_comments")

    def list_pain_index(self, pain_code: str, bv: str, batch: str) -> list[dict[str, Any]]:
        """TODO(A): scanPainEvidence(painCode,bv,batch)（或前缀 scan pain_code|salt|bv|batch）。
        返回 [{pain_code,bv,batch,rpid,excerpt,conf(float),score(float)}]。
        """
        self._todo("list_pain_index")

    def replace_pain_index_for_comment(
        self, bv: str, batch: str, rpid: str, rows: list[dict[str, Any]]
    ) -> None:
        """TODO(A): 人工改判后同步索引。可先 Delete 该 rpid 在各 pain_code 下的旧行，再 Put rows；
        或决定只让服务层用 t_comment 校验（服务层已容错，但 t_pain_index 直接查询仍需一致）。
        """
        self._todo("replace_pain_index_for_comment")

    def update_comment_ai(self, bv: str, batch: str, rpid: str, updates: dict[str, Any]) -> dict[str, Any] | None:
        """TODO(A): 调用 hbase-sdk.putCommentAI(rowKey, aiCols) 或直接 Put cf_a。
        updates 键仅来自 AI 列：pain_codes(逗号串), sentiment, conf, evidence(str), risk,
        review_reasons(逗号串), label_version, is_ad, ad_type, shill_score。
        RowKey 用 stone_core.rowkeys.comment_rowkey(bv,batch,rpid)（MD5 公式见交接文档）。
        返回更新后的扁平 comment（同 list_comments 单条），不存在返回 None。
        注意：人工回写不应改 cf_b，也不应覆盖历史多版本策略（cf_a VERSIONS=3）。
        """
        self._todo("update_comment_ai")

    # ---- t_review_queue ----
    def list_review_queue(self, batch: str | None = None, status: str | None = None) -> list[dict[str, Any]]:
        """TODO(A): scan ns_stone:t_review_queue，RowKey=batch|rpid；按 batch/status 过滤（status=all 不过滤）。
        解析 q:labels JSON 为 labels(dict)，q:reasons 逗号串为 reasons(list)；
        返回 [{batch,rpid,bv,content,labels,conf(float),status,reviewer,reasons,...}]。
        """
        self._todo("list_review_queue")

    def save_review_item(self, item: dict[str, Any]) -> None:
        """TODO(A): t_review_queue Put(rowkey=batch|rpid)：
        q:content,labels(json),conf,status,reviewer,bv,reasons 以及 resolution(json?)/
        reviewed_at 等扩展列若存在。q:status 只能是 pending/accepted/modified/dismissed。
        """
        self._todo("save_review_item")

    # ---- admin 扩展数据（生产可按文档建议放 HBase/配置中心/JSON 侧车） ----
    def list_seed_bvs(self) -> list[dict[str, Any]]:
        """TODO(A): seed_bv 白名单（可读 config/seed_bv.csv 或自建表）。"""
        self._todo("list_seed_bvs")

    def upsert_seed(self, item: dict[str, Any]) -> dict[str, Any]:
        """TODO(A): 新增/更新白名单条目 {bv,seed_type,title,enabled}。"""
        self._todo("upsert_seed")

    def delete_seed(self, bv: str) -> bool:
        """TODO(A): 删除白名单条目；不存在返回 False。"""
        self._todo("delete_seed")

    def list_machine_map(self) -> dict[str, str]:
        """TODO(A): BV→机型 人工映射（v1 不做自动识别）。"""
        self._todo("list_machine_map")

    def set_machine(self, bv: str, machine: str) -> None:
        """TODO(A): 写入 BV→机型 映射。"""
        self._todo("set_machine")

    def delete_machine(self, bv: str) -> bool:
        """TODO(A): 删除映射，不存在返回 False。"""
        self._todo("delete_machine")

    def list_triggers(self) -> list[dict[str, Any]]:
        """TODO(A): 批次触发任务队列（给采集/Spark 调度器消费）。"""
        self._todo("list_triggers")

    def add_trigger(self, trigger: dict[str, Any]) -> dict[str, Any]:
        """TODO(A): 持久化触发请求；真正的爬虫/Spark 触发 worker 由 A 实现。"""
        self._todo("add_trigger")

    def get_guide(self) -> dict[str, Any]:
        """TODO(A): 读取 config/guide.json（或 t_guide）；返回 {version,note,items:[...]}。"""
        self._todo("get_guide")

    def append_review_audit(self, entry: dict[str, Any]) -> None:
        """TODO(A): 复核审计日志（可用 HBase 表或日志/JSON 侧车），不得记录明文 mid/昵称。"""
        self._todo("append_review_audit")
