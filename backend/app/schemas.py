"""POST/PUT 请求体模型。响应体由服务层白名单构造（避免误带敏感字段）。"""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, Field


class ReviewRequest(BaseModel):
    rpid: str | int
    action: str = Field(description="accept | override | delete")
    pain_code: str | None = Field(default=None, description="override 时必填；NONE 表示清空")
    batch: str | None = None
    reviewer: str | None = None


class PublishRequest(BaseModel):
    action: str = Field(description="publish | unpublish")
    reviewer: str | None = None


class SeedBvRequest(BaseModel):
    bv: str
    seed_type: str
    title: str | None = None
    enabled: bool = True


class MachineRequest(BaseModel):
    machine: str


class TriggerRequest(BaseModel):
    batch: str | None = None
    bvs: list[str] | str | None = None
    requested_by: str | None = None


def body_to_dict(model: BaseModel) -> dict[str, Any]:
    return model.model_dump()
