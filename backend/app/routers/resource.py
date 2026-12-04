"""统一资源接口：查询、导出、登记和动作按模块 key 分派到领域服务。"""
from __future__ import annotations

import csv
import io
from typing import Any

from fastapi import APIRouter, HTTPException, Query, Request
from fastapi.responses import StreamingResponse

from app.schemas import (
    ActionPayload,
    ActionResult,
    ChecklistSupplementPayload,
    DateMigrationPayload,
    EntryPayload,
    PageResult,
    RollbackMigrationPayload,
)
from app.services import service_for

router = APIRouter(prefix="/api", tags=["业务资源"])


def require_service(module: str):
    service = service_for(module)
    if service is None:
        raise HTTPException(status_code=404, detail=f"未知业务模块：{module}")
    return service


@router.get("/{module}", response_model=PageResult[dict])
def list_entries(
    module: str,
    request: Request,
    keyword: str | None = Query(default=None),
    status: str | None = Query(default=None),
    page: int = Query(default=1, ge=1),
    size: int = Query(default=20, ge=1, le=200),
) -> PageResult[dict]:
    service = require_service(module)
    filters = {
        key: value.strip()
        for key, value in request.query_params.items()
        if key in service.LIST_FIELDS and value.strip()
    }
    items, total = service.list_entries(
        filters=filters, keyword=keyword, status=status, page=page, size=size)
    return PageResult(items=items, total=total, page=page, size=size)


@router.get("/{module}/export")
def export_entries(
    module: str,
    request: Request,
    keyword: str | None = Query(default=None),
    status: str | None = Query(default=None),
) -> StreamingResponse:
    service = require_service(module)
    filters = {
        key: value.strip()
        for key, value in request.query_params.items()
        if key in service.LIST_FIELDS and value.strip()
    }
    items, _ = service.list_entries(
        filters=filters, keyword=keyword, status=status, page=1, size=1_000_000)
    output = io.StringIO()
    output.write("\ufeff")
    writer = csv.writer(output, lineterminator="\n")
    writer.writerow(["id", *service.LIST_FIELDS, "status"])
    for item in items:
        values = [item.get("id"), *(item.get(field, "") for field in service.LIST_FIELDS),
                  item.get("status", "")]
        writer.writerow([
            "'" + str(value) if str(value or "").startswith(("=", "+", "-", "@")) else value
            for value in values
        ])
    return StreamingResponse(
        iter([output.getvalue()]), media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{module}.csv"'},
    )


# ===== S11 观测日期格式迁移与仪器校准复核清单 =====
# 注意：下面的两段式固定路径（如 /instrument/review-checklist）必须注册在
# /{module}/{entry_id} 之前，否则会被整数 entry_id 路由抢先并返回 422。


@router.get("/instrument/review-checklist")
def instrument_review_checklist(
    business_timezone: str | None = Query(default=None),
) -> dict[str, Any]:
    """仪器校准复核清单：迁移后的观测业务日期对齐校准期限。"""
    service = require_service("instrument")
    return service.review_checklist(tz_name=business_timezone)


@router.get("/instrument/calibration-checklist")
def instrument_calibration_checklist(
    business_timezone: str | None = Query(default=None),
) -> dict[str, Any]:
    """复核清单的别名路径（校准核对口径一致）。"""
    service = require_service("instrument")
    return service.review_checklist(tz_name=business_timezone)


@router.get("/observation/review-checklist")
def observation_review_checklist(
    business_timezone: str | None = Query(default=None),
) -> dict[str, Any]:
    """同一复核清单的观测模块入口，方便观测侧复核员直接核对。"""
    service = require_service("instrument")
    return service.review_checklist(tz_name=business_timezone)


@router.get("/observation/calibration-checklist")
def observation_calibration_checklist(
    business_timezone: str | None = Query(default=None),
) -> dict[str, Any]:
    """观测模块下的校准复核清单别名。"""
    service = require_service("instrument")
    return service.review_checklist(tz_name=business_timezone)


@router.post("/instrument/review-checklist/sync")
def sync_instrument_review_checklist() -> dict[str, Any]:
    """重算清单并保存同步快照（转换结果同步到校准复核清单的留痕动作）。"""
    service = require_service("instrument")
    return service.sync_review_checklist()


@router.post("/instrument/calibration-checklist/sync")
def sync_instrument_calibration_checklist() -> dict[str, Any]:
    """清单同步快照的别名路径。"""
    service = require_service("instrument")
    return service.sync_review_checklist()


@router.post("/instrument/review-checklist/supplement")
def supplement_review_checklist(payload: ChecklistSupplementPayload) -> ActionResult:
    """校准端对清单条目补证；无法转换的旧值凭原输入登记核对依据。"""
    service = require_service("instrument")
    item, message = service.supplement_review_item(
        payload.observation_id,
        payload.evidence,
        confirmed_business_date=payload.confirmed_business_date,
        reviewer=payload.reviewer,
    )
    return ActionResult(ok=item is not None, message=message,
                        entry=item if item is not None else None)


@router.post("/observation/date-migration/run")
def run_observation_date_migration(payload: DateMigrationPayload | None = None) -> dict[str, Any]:
    """执行存量观测时间迁移；dry_run 只预览不落库。"""
    payload = payload or DateMigrationPayload()
    service = require_service("observation")
    report = service.run_date_migration(
        dry_run=payload.dry_run,
        force=payload.force,
        tz_name=payload.business_timezone,
    )
    return {"ok": True, **report}


@router.get("/observation/date-migration/status")
def observation_date_migration_status() -> dict[str, Any]:
    """迁移进度、口径分布、待补证清单与历史批次。"""
    service = require_service("observation")
    return service.migration_status()


@router.get("/observation/date-migration/batches")
def observation_date_migration_batches() -> dict[str, Any]:
    service = require_service("observation")
    return {"ok": True, "batches": service.migration_batches()}


@router.post("/observation/date-migration/rollback")
def rollback_observation_date_migration(payload: RollbackMigrationPayload) -> dict[str, Any]:
    """按批次回滚日期格式迁移：恢复原输入字段，不删除记录、不丢补证。"""
    service = require_service("observation")
    return service.rollback_date_migration(payload.batch_id)


@router.post("/observation/migrate")
@router.post("/observation/migrate-dates")
def migrate_observation_dates_alias(payload: DateMigrationPayload | None = None) -> dict[str, Any]:
    """迁移触发的简短别名路径，行为与 /observation/date-migration/run 一致。"""
    payload = payload or DateMigrationPayload()
    service = require_service("observation")
    report = service.run_date_migration(
        dry_run=payload.dry_run,
        force=payload.force,
        tz_name=payload.business_timezone,
    )
    return {"ok": True, **report}


@router.get("/observation/migration-status")
def observation_migration_status_alias() -> dict[str, Any]:
    """迁移状态的简短别名路径。"""
    service = require_service("observation")
    return service.migration_status()


@router.get("/{module}/{entry_id}", response_model=dict)
def get_entry(module: str, entry_id: int) -> dict[str, Any]:
    service = require_service(module)
    entry = service.get_entry(entry_id)
    if entry is None:
        raise HTTPException(status_code=404, detail=f"{service.ENTITY} {entry_id} 不存在或已归档")
    return entry


@router.post("/{module}", response_model=ActionResult)
def create_entry(module: str, payload: EntryPayload) -> ActionResult:
    service = require_service(module)
    entry, missing = service.create_entry(payload.values)
    if missing:
        return ActionResult(ok=False, message=f"缺少必填字段：{'、'.join(missing)}")
    return ActionResult(ok=True, message=f"{service.ENTITY}已登记", entry=entry)


@router.post("/{module}/{entry_id}/actions", response_model=ActionResult)
def run_action(module: str, entry_id: int, payload: ActionPayload) -> ActionResult:
    service = require_service(module)
    entry, message = service.run_action(entry_id, payload.action.strip())
    return ActionResult(ok=entry is not None, message=message, entry=entry)
