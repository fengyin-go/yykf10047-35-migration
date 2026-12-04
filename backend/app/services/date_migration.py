"""观测时间存量迁移：混用纯日期 / 带时区日期时间 → 带格式版本 + 追溯口径。

设计约束（来自 S11 验收口径）：

1. 纯日期只落 ``业务日期``，``观测时刻`` 为空并显式标注「未记录精确时刻」，
   绝不补一个虚构的时分秒。
2. 带时区值保留 ``原始观测时间``，规范值按业务时区格式化，``业务日期`` 由时区换算
   得到（例如 ``2026-06-30T20:30:00Z`` 在 Asia/Shanghai 为 ``2026-07-01``）。
3. 无法转换的旧值不覆盖 ``观测时间``，原样保留并置 ``日期状态=待补证``。
4. 迁移只增追溯字段、不改写记录身份；每批保存迁移前快照，支持按批次回滚，
   回滚不删除任何旧记录，也不丢掉迁移后产生的补证信息。
"""
from __future__ import annotations

import copy
from datetime import datetime, timezone
import uuid
from typing import Any, Callable

from app.dates import (
    DATE_FORMAT_VERSION,
    PROVENANCE_KEYS,
    SUPPLEMENT_KEYS,
    InterpretedTime,
    interpret_time_value,
)

MIGRATION_KIND = "observation-date-format-v2"
MODULE = "observation"


def new_batch_id(now: datetime | None = None) -> str:
    moment = now or datetime.now(timezone.utc)
    return f"obs-date-{moment.strftime('%Y%m%d%H%M%S')}-{uuid.uuid4().hex[:6]}"


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _row_label(row: dict[str, Any]) -> str:
    return str(row.get("登记编号") or row.get("观测编号") or f"#{row.get('id')}")


def apply_interpretation(row: dict[str, Any], interpreted: InterpretedTime, *,
                          batch_id: str | None = None, stamped_at: str | None = None,
                          migrated: bool = True) -> dict[str, Any]:
    """把解释结果合并进一行；返回该行的迁移结果描述。"""
    before_value = row.get("观测时间")
    provenance = interpreted.provenance()

    if interpreted.ok:
        # 规范的带格式版本：纯日期保持 YYYY-MM-DD；日期时间用业务时区 ISO 格式。
        row["观测时间"] = interpreted.canonical
    # 无法解析时保持原「观测时间」不动——原输入就是唯一可追溯凭据。
    row.update(provenance)

    if migrated and batch_id:
        row["日期迁移批次"] = batch_id
        row["日期迁移时间"] = stamped_at or now_iso()
        row["迁移状态"] = "已迁移" if interpreted.ok else "无法转换·待补证"
    elif not migrated:
        row["迁移状态"] = row.get("迁移状态") or "新登记"

    return {
        "id": row.get("id"),
        "登记编号": row.get("登记编号"),
        "label": _row_label(row),
        "raw": interpreted.raw,
        "previous_observation_time": before_value,
        "canonical": row.get("观测时间"),
        "ok": interpreted.ok,
        "kind": interpreted.kind,
        "precision_code": interpreted.precision,
        "business_date": interpreted.business_date,
        "business_datetime": interpreted.business_datetime,
        "basis": interpreted.basis,
        "tz": interpreted.tz_name,
        "status": "migrated" if interpreted.ok else "unconvertible",
        "message": interpreted.message,
    }


def migrate_rows(
    rows: list[dict[str, Any]],
    *,
    tz_name: str | None = None,
    batch_id: str | None = None,
    stamped_at: str | None = None,
    force: bool = False,
) -> dict[str, Any]:
    """就地迁移一批观测记录行，返回报告（含迁移前快照 ``before``）。

    ``rows`` 会被原地修改；调用方负责在存储事务内持久化。
    """
    batch_id = batch_id or new_batch_id()
    stamped_at = stamped_at or now_iso()
    before: dict[str, Any] = {}
    items: list[dict[str, Any]] = []
    counts = {"scanned": 0, "migrated": 0, "already_current": 0, "unconvertible": 0}

    for row in rows:
        counts["scanned"] += 1
        row_id = row.get("id")
        already = (
            not force
            and row.get("日期格式版本") == DATE_FORMAT_VERSION
            and row.get("日期状态") == "已格式化"
            and bool(row.get("日期迁移批次") or row.get("迁移状态") == "新登记")
        )
        if already:
            counts["already_current"] += 1
            items.append({
                "id": row_id,
                "登记编号": row.get("登记编号"),
                "label": _row_label(row),
                "raw": row.get("原始观测时间", row.get("观测时间")),
                "canonical": row.get("观测时间"),
                "ok": True,
                "status": "current",
                "business_date": row.get("业务日期"),
                "precision_code": row.get("时刻精度码"),
                "basis": row.get("日期口径"),
                "tz": row.get("业务时区"),
                "message": "已是带格式版本，跳过",
            })
            continue

        # 保存受影响行的迁移前完整快照（仅首次处理；强制重跑也保留最早原貌）。
        before[str(row_id)] = copy.deepcopy(row)
        interpreted = interpret_time_value(row.get("观测时间"), tz_name)
        item = apply_interpretation(
            row, interpreted, batch_id=batch_id, stamped_at=stamped_at, migrated=True,
        )
        items.append(item)
        if interpreted.ok:
            counts["migrated"] += 1
        else:
            counts["unconvertible"] += 1

    report = {
        "ok": True,
        "batch_id": batch_id,
        "kind": MIGRATION_KIND,
        "created_at": stamped_at,
        "business_timezone": tz_name or "",
        "force": force,
        "counts": counts,
        "items": items,
        "before": before,
    }
    return report


def rollback_rows(rows: list[dict[str, Any]], before: dict[str, Any]) -> dict[str, Any]:
    """按迁移前快照做字段级回滚：恢复原「观测时间」并清除迁移口径键。

    记录本身一律保留；迁移之后新增的校准补证（``SUPPLEMENT_KEYS``）也保留，
    避免回滚静默丢失复核成果。
    """
    restored = 0
    missing: list[Any] = []
    for row in rows:
        snapshot = before.get(str(row.get("id")))
        if snapshot is None:
            continue
        row["观测时间"] = snapshot.get("观测时间")
        for key in PROVENANCE_KEYS:
            row.pop(key, None)
        # 快照里若原本就有补证键（理论上不会），恢复之。
        for key in SUPPLEMENT_KEYS:
            if key in snapshot:
                row[key] = copy.deepcopy(snapshot[key])
        restored += 1
    snapshot_ids = set(before.keys())
    present_ids = {str(row.get("id")) for row in rows}
    missing = sorted(snapshot_ids - present_ids, key=lambda x: int(x) if str(x).isdigit() else x)
    return {"restored": restored, "missing_ids": missing, "kept_supplements": True}


# ---- 与存储连接编排的服务级入口（由 ObservationService 调用） ----

def run_migration_with_store(
    store: Any,
    *,
    tz_name: str | None = None,
    dry_run: bool = False,
    force: bool = False,
    id_factory: Callable[[], str] | None = None,
) -> dict[str, Any]:
    """在 ``store.edit("observation")`` 事务内执行迁移并登记批次快照。"""
    batch_id = (id_factory() if id_factory else new_batch_id())
    if dry_run:
        preview_rows = copy.deepcopy(store.rows(MODULE))
        report = migrate_rows(
            preview_rows, tz_name=tz_name, batch_id=batch_id, force=force,
        )
        report["dry_run"] = True
        report.pop("before", None)
        return report

    with store.edit(MODULE):
        rows = store.rows(MODULE)
        report = migrate_rows(rows, tz_name=tz_name, batch_id=batch_id, force=force)
        db = store.active_connection()
        batch_record = {
            "batch_id": report["batch_id"],
            "kind": MIGRATION_KIND,
            "created_at": report["created_at"],
            "business_timezone": report["business_timezone"]
            or _tz_from_report(report),
            "summary": {k: v for k, v in report.items() if k in ("counts", "force", "dry_run")},
            "before": report["before"],
        }
        store.save_migration_batch(batch_record, db=db)
    report["dry_run"] = False
    report["message"] = (
        f"观测时间迁移完成：扫描 {report['counts']['scanned']} 条，"
        f"规范化 {report['counts']['migrated']} 条，"
        f"无法转换保留原值 {report['counts']['unconvertible']} 条，"
        f"已为最新 {report['counts']['already_current']} 条。批次 {report['batch_id']}"
    )
    return report


def rollback_with_store(store: Any, batch_id: str) -> dict[str, Any]:
    batch = store.get_migration_batch(batch_id)
    if batch is None:
        return {"ok": False, "message": f"迁移批次 {batch_id} 不存在或已被清理"}
    with store.edit(MODULE):
        rows = store.rows(MODULE)
        result = rollback_rows(rows, batch.get("before", {}))
        store.mark_batch_rolled_back(batch_id, now_iso(), db=store.active_connection())
    return {
        "ok": True,
        "batch_id": batch_id,
        "message": (
            f"已按批次 {batch_id} 回滚 {result['restored']} 条观测记录的日期格式，"
            "旧记录与原输入均保留，校准补证信息未删除。"
        ),
        **result,
    }


def _tz_from_report(report: dict[str, Any]) -> str:
    for item in report.get("items", []):
        if item.get("tz"):
            return item["tz"]
    return "Asia/Shanghai"


def migration_status_with_store(store: Any) -> dict[str, Any]:
    rows = store.rows(MODULE)
    by_state: dict[str, int] = {}
    by_precision: dict[str, int] = {}
    unresolved: list[dict[str, Any]] = []
    for row in rows:
        state = str(row.get("日期状态") or "未迁移")
        by_state[state] = by_state.get(state, 0) + 1
        precision = str(row.get("时刻精度码") or "未解释")
        by_precision[precision] = by_precision.get(precision, 0) + 1
        if row.get("日期状态") == "待补证":
            unresolved.append({
                "id": row.get("id"),
                "登记编号": row.get("登记编号"),
                "原始观测时间": row.get("原始观测时间", row.get("观测时间")),
                "业务日期": row.get("业务日期"),
                "日期迁移批次": row.get("日期迁移批次"),
            })
    batches = store.list_migration_batches()
    latest = batches[0] if batches else None
    return {
        "module": MODULE,
        "total": len(rows),
        "by_date_state": by_state,
        "by_precision": by_precision,
        "unresolved": unresolved,
        "batches": [
            {
                "batch_id": b["batch_id"],
                "created_at": b["created_at"],
                "business_timezone": b["business_timezone"],
                "summary": b["summary"],
                "rolled_back_at": b["rolled_back_at"],
            }
            for b in batches[:20]
        ],
        "latest_batch_id": latest["batch_id"] if latest else None,
    }
