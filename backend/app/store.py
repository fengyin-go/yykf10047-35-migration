"""Durable module records; a write transaction holds its snapshot through validation."""

from contextlib import closing, contextmanager
from contextvars import ContextVar
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import sqlite3
from typing import Any

from app.seed import SEED_ROWS


class Store:
    def __init__(self, path: str | Path | None = None):
        self.path = Path(path or os.environ.get("WORKBENCH_DB", "runtime/workbench.sqlite3"))
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.active = ContextVar("workbench_transaction", default=None)
        with closing(self.connect()) as db, db:
            db.execute(
                "CREATE TABLE IF NOT EXISTS modules (name TEXT PRIMARY KEY, records TEXT NOT NULL)"
            )
            # 日期格式迁移批次：保存每批迁移的计数与受影响行迁移前快照，支持审计与回滚。
            db.execute(
                "CREATE TABLE IF NOT EXISTS migration_batches ("
                "batch_id TEXT PRIMARY KEY, kind TEXT NOT NULL, created_at TEXT NOT NULL, "
                "business_tz TEXT NOT NULL, summary TEXT NOT NULL, before TEXT NOT NULL, "
                "rolled_back_at TEXT)"
            )
            # 仪器校准复核清单的最近一次同步快照。
            db.execute(
                "CREATE TABLE IF NOT EXISTS checklist_snapshots ("
                "id INTEGER PRIMARY KEY AUTOINCREMENT, created_at TEXT NOT NULL, payload TEXT NOT NULL)"
            )
            db.executemany(
                "INSERT OR IGNORE INTO modules VALUES (?,?)",
                [
                    (name, json.dumps(rows, ensure_ascii=False))
                    for name, rows in SEED_ROWS.items()
                ],
            )

    def connect(self):
        return sqlite3.connect(self.path, timeout=10)

    def active_connection(self):
        """返回事务上下文中正在写入的连接（迁移批次与业务数据同事务落库）。"""
        active = self.active.get()
        return active[0] if active else None

    @contextmanager
    def edit(self, module):
        with closing(self.connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            records = self.read(db, module)
            token = self.active.set((db, module, records))
            try:
                yield
                db.execute(
                    "UPDATE modules SET records=? WHERE name=?",
                    (json.dumps(records, ensure_ascii=False), module),
                )
            finally:
                self.active.reset(token)

    @staticmethod
    def read(db, module):
        row = db.execute(
            "SELECT records FROM modules WHERE name=?", (module,)
        ).fetchone()
        return json.loads(row[0]) if row else []

    def module_names(self):
        return sorted(SEED_ROWS)

    def rows(self, module):
        active = self.active.get()
        if active:
            db, current, records = active
            return records if module == current else self.read(db, module)
        with closing(self.connect()) as db:
            return self.read(db, module)

    def find(self, module, entry_id):
        return next((row for row in self.rows(module) if row["id"] == entry_id), None)

    def overview(self):
        with closing(self.connect()) as db:
            modules = []
            for key, encoded in db.execute(
                "SELECT name, records FROM modules ORDER BY name"
            ):
                rows = json.loads(encoded)
                modules.append(
                    dict(
                        name=key,
                        created=len(rows),
                        pending=sum(bool(r.get("pending")) for r in rows),
                        abnormal=sum(bool(r.get("abnormal")) for r in rows),
                    )
                )
        cards = [{"label": "业务模块", "value": len(modules)}]
        for field, label in [
            ("created", "记录总数"),
            ("pending", "待处理"),
            ("abnormal", "异常量"),
        ]:
            cards.append({"label": label, "value": sum(row[field] for row in modules)})
        return {"cards": cards, "modules": modules}

    # ---- 日期迁移批次与复核清单快照（S11） ----

    def save_migration_batch(self, batch: dict[str, Any], db: sqlite3.Connection | None = None) -> None:
        """持久化一个迁移批次（含迁移前快照）。可复用编辑事务里的连接。"""
        payload = (
            batch["batch_id"], batch.get("kind", "observation-date-format-v2"),
            batch["created_at"], batch.get("business_timezone", ""),
            json.dumps(batch.get("summary", {}), ensure_ascii=False),
            json.dumps(batch.get("before", {}), ensure_ascii=False), None,
        )
        if db is not None:
            db.execute(
                "INSERT OR REPLACE INTO migration_batches "
                "(batch_id, kind, created_at, business_tz, summary, before, rolled_back_at) "
                "VALUES (?,?,?,?,?,?,?)",
                payload,
            )
            return
        with closing(self.connect()) as conn, conn:
            conn.execute(
                "INSERT OR REPLACE INTO migration_batches "
                "(batch_id, kind, created_at, business_tz, summary, before, rolled_back_at) "
                "VALUES (?,?,?,?,?,?,?)",
                payload,
            )

    def mark_batch_rolled_back(self, batch_id: str, rolled_back_at: str,
                               db: sqlite3.Connection | None = None) -> None:
        if db is not None:
            db.execute(
                "UPDATE migration_batches SET rolled_back_at=? WHERE batch_id=?",
                (rolled_back_at, batch_id),
            )
            return
        with closing(self.connect()) as conn, conn:
            conn.execute(
                "UPDATE migration_batches SET rolled_back_at=? WHERE batch_id=?",
                (rolled_back_at, batch_id),
            )

    def list_migration_batches(self) -> list[dict[str, Any]]:
        with closing(self.connect()) as conn:
            rows = conn.execute(
                "SELECT batch_id, kind, created_at, business_tz, summary, before, rolled_back_at "
                "FROM migration_batches ORDER BY rowid DESC"
            ).fetchall()
        batches = []
        for batch_id, kind, created_at, tz_name, summary, before, rolled_back_at in rows:
            batches.append({
                "batch_id": batch_id,
                "kind": kind,
                "created_at": created_at,
                "business_timezone": tz_name,
                "summary": json.loads(summary or "{}"),
                "before": json.loads(before or "{}"),
                "rolled_back_at": rolled_back_at,
            })
        return batches

    def get_migration_batch(self, batch_id: str) -> dict[str, Any] | None:
        for batch in self.list_migration_batches():
            if batch["batch_id"] == batch_id:
                return batch
        return None

    def save_checklist_snapshot(self, payload: dict[str, Any]) -> int:
        created_at = payload.get("synced_at") or datetime.now(timezone.utc).isoformat()
        with closing(self.connect()) as conn, conn:
            cursor = conn.execute(
                "INSERT INTO checklist_snapshots (created_at, payload) VALUES (?,?)",
                (created_at, json.dumps(payload, ensure_ascii=False)),
            )
            return int(cursor.lastrowid)

    def latest_checklist_snapshot(self) -> dict[str, Any] | None:
        with closing(self.connect()) as conn:
            row = conn.execute(
                "SELECT payload FROM checklist_snapshots ORDER BY id DESC LIMIT 1"
            ).fetchone()
        return json.loads(row[0]) if row else None


store = Store()
