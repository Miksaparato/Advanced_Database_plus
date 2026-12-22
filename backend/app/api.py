"""v1 REST 路由：7 个正式接口 + 管理扩展接口（扩展接口见 docs/CONTRACT_IMPLEMENTATION.md）。"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Query, Request

from . import services
from .schemas import (
    MachineRequest,
    PublishRequest,
    ReviewRequest,
    SeedBvRequest,
    TriggerRequest,
    body_to_dict,
)

router = APIRouter(prefix="/api/v1")


def _repo(request: Request):
    return request.app.state.repo


def _settings(request: Request):
    return request.app.state.settings


@router.get("/health", tags=["meta"], summary="健康检查")
def health(request: Request) -> dict[str, Any]:
    repo = _repo(request)
    settings = _settings(request)
    repo_health = repo.health()
    return {
        "status": "ok" if repo_health.get("ok") else "degraded",
        "app": settings.app_name,
        "version": settings.app_version,
        "data_mode": repo.mode,
        "repository": repo_health,
    }


# ---------------------------------------------------------------- 7 个 v1 正式接口
@router.get("/videos", tags=["public"], summary="视频列表（t_bv_meta + 已发布风险摘要）")
def videos(request: Request, seed_type: str | None = Query(default=None)) -> dict[str, Any]:
    return services.list_videos(_repo(request), seed_type)


@router.get("/report/{bv}", tags=["public"], summary="视频研判报告")
def report(request: Request, bv: str, batch: str | None = Query(default="latest")) -> dict[str, Any]:
    return services.get_report(_repo(request), bv, batch)


@router.get("/evidence", tags=["public"], summary="痛点证据链（cursor 分页）")
def evidence(
    request: Request,
    pain_code: str = Query(...),
    bv: str = Query(...),
    batch: str | None = Query(default="latest"),
    cursor: str | None = Query(default=None),
    limit: int | None = Query(default=None),
) -> dict[str, Any]:
    settings = _settings(request)
    return services.get_evidence(
        _repo(request),
        pain_code=pain_code,
        bv=bv,
        batch_param=batch,
        cursor=cursor,
        limit=limit if limit is not None else settings.default_evidence_limit,
        max_limit=settings.max_evidence_limit,
    )


@router.get("/machines", tags=["public"], summary="机型对比（按口径合并，不平均分）")
def machines(request: Request) -> dict[str, Any]:
    return services.list_machines(_repo(request))


@router.get("/guide", tags=["public"], summary="避坑指南（只返回已发布条目）")
def guide(request: Request, pain_code: str | None = Query(default=None)) -> dict[str, Any]:
    return services.get_guide(_repo(request), pain_code)


@router.get("/admin/review-queue", tags=["admin"], summary="复核队列")
def review_queue(
    request: Request,
    batch: str | None = Query(default=None),
    status: str = Query(default="pending"),
) -> dict[str, Any]:
    return services.list_review_queue(_repo(request), batch=batch, status=status)


@router.post("/admin/review", tags=["admin"], summary="采纳 / 改判 pain_code / 删除误标")
def review(request: Request, body: ReviewRequest) -> dict[str, Any]:
    return services.submit_review(_repo(request), body_to_dict(body))


# ---------------------------------------------------------------- 管理扩展（P4 需要，非 v1 七个正式接口）
@router.get("/admin/reports", tags=["admin"], summary="[扩展] 全部批次聚合与发布状态")
def admin_reports(
    request: Request,
    bv: str | None = Query(default=None),
    status: str | None = Query(default="all"),
) -> dict[str, Any]:
    return services.admin_list_reports(_repo(request), bv=bv, status=status)


@router.post("/admin/reports/{bv}/{batch}/publish", tags=["admin"], summary="[扩展] 发布 / 撤回结论")
def admin_publish(request: Request, bv: str, batch: str, body: PublishRequest) -> dict[str, Any]:
    return services.set_publish_status(_repo(request), bv, batch, body_to_dict(body))


@router.get("/admin/seed-bvs", tags=["admin"], summary="[扩展] 种子 BV 白名单")
def admin_seed_bvs(request: Request) -> dict[str, Any]:
    return services.list_seed_bvs(_repo(request))


@router.post("/admin/seed-bvs", tags=["admin"], summary="[扩展] 新增/更新种子 BV")
def admin_add_seed(request: Request, body: SeedBvRequest) -> dict[str, Any]:
    return services.add_or_update_seed(_repo(request), body_to_dict(body))


@router.delete("/admin/seed-bvs/{bv}", tags=["admin"], summary="[扩展] 删除种子 BV")
def admin_delete_seed(request: Request, bv: str) -> dict[str, Any]:
    return services.delete_seed(_repo(request), bv)


@router.get("/admin/machine-map", tags=["admin"], summary="[扩展] BV→机型映射")
def admin_machine_map(request: Request) -> dict[str, Any]:
    return services.list_machine_map(_repo(request))


@router.put("/admin/machine-map/{bv}", tags=["admin"], summary="[扩展] 保存 BV→机型映射")
def admin_set_machine(request: Request, bv: str, body: MachineRequest) -> dict[str, Any]:
    return services.set_machine(_repo(request), bv, body_to_dict(body))


@router.delete("/admin/machine-map/{bv}", tags=["admin"], summary="[扩展] 删除 BV→机型映射")
def admin_delete_machine(request: Request, bv: str) -> dict[str, Any]:
    return services.delete_machine(_repo(request), bv)


@router.post("/admin/batches/trigger", tags=["admin"], summary="[扩展] 触发批次（入队，由 A 的调度器消费）")
def admin_trigger_batch(request: Request, body: TriggerRequest) -> dict[str, Any]:
    return services.trigger_batch(_repo(request), body_to_dict(body))


@router.get("/admin/triggers", tags=["admin"], summary="[扩展] 最近批次触发请求")
def admin_triggers(request: Request) -> dict[str, Any]:
    return services.list_triggers(_repo(request))
