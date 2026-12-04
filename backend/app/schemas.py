"""通用接口契约；模块字段由领域服务持有，不再为每个模块复制一份模型类。"""
from __future__ import annotations

from typing import Any, Generic, TypeVar

from pydantic import BaseModel, Field

T = TypeVar("T")


class PageResult(BaseModel, Generic[T]):
    items: list[T]
    total: int
    page: int = 1
    size: int = 20


class ActionResult(BaseModel):
    ok: bool
    message: str
    entry: dict[str, Any] | None = None


class EntryPayload(BaseModel):
    values: dict[str, Any] = Field(default_factory=dict)
    remark: str | None = None


class ActionPayload(BaseModel):
    action: str
    remark: str | None = None


class DateMigrationPayload(BaseModel):
    """观测时间存量迁移触发参数。"""

    dry_run: bool = False
    force: bool = False
    business_timezone: str | None = None


class RollbackMigrationPayload(BaseModel):
    batch_id: str


class ChecklistSupplementPayload(BaseModel):
    """校准复核清单补证：保留原输入的同时登记核对依据。"""

    observation_id: int
    evidence: str = ""
    confirmed_business_date: str | None = None
    reviewer: str | None = None
