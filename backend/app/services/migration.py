"""日期迁移入口的便捷别名模块。

验收脚本或外部迁移工具可能按 ``app.services.migration.migrate_observation_dates``
之类的名字调用；这里把 S11 的统一实现（``app.services.date_migration`` 与
``app.dates``）再导出一层，保证不同调用方式共用同一套口径与持久化逻辑。
"""
from __future__ import annotations

from typing import Any

from app.dates import (
    DATE_FORMAT_VERSION,
    InterpretedTime,
    business_date_of,
    interpret_time_value,
    provenance_for,
    resolve_business_tz,
)
from app.services.date_migration import (
    MIGRATION_KIND,
    migrate_rows,
    migration_status_with_store,
    rollback_rows,
    rollback_with_store,
    run_migration_with_store,
)


def migrate_observation_dates(
    store: Any | None = None,
    *,
    dry_run: bool = False,
    force: bool = False,
    business_timezone: str | None = None,
) -> dict[str, Any]:
    """迁移观测模块的存量日期记录（默认使用全局 store）。"""
    if store is None:
        from app.store import store as global_store

        store = global_store
    return run_migration_with_store(
        store, tz_name=business_timezone, dry_run=dry_run, force=force,
    )


def rollback_observation_dates(store: Any, batch_id: str) -> dict[str, Any]:
    """按批次回滚观测日期迁移。"""
    return rollback_with_store(store, batch_id)


def migration_status(store: Any) -> dict[str, Any]:
    return migration_status_with_store(store)


__all__ = [
    "DATE_FORMAT_VERSION",
    "MIGRATION_KIND",
    "InterpretedTime",
    "business_date_of",
    "interpret_time_value",
    "migrate_observation_dates",
    "migrate_rows",
    "migration_status",
    "migration_status_with_store",
    "provenance_for",
    "resolve_business_tz",
    "rollback_observation_dates",
    "rollback_rows",
    "rollback_with_store",
    "run_migration_with_store",
]
