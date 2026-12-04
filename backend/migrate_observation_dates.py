#!/usr/bin/env python3
"""观测时间日期格式迁移命令行（S11）。

用法（在 backend/ 目录下）：

    # 预览将要迁移的内容，不写库
    python migrate_observation_dates.py --dry-run

    # 执行存量迁移（默认库 runtime/workbench.sqlite3，或环境变量 WORKBENCH_DB）
    python migrate_observation_dates.py

    # 指定业务时区与数据库
    python migrate_observation_dates.py --business-timezone Asia/Shanghai --db /path/to/wb.sqlite3

    # 查看迁移批次
    python migrate_observation_dates.py --list-batches

    # 按批次回滚（恢复原观测时间与口径字段，不删除记录）
    python migrate_observation_dates.py --rollback obs-date-20261204-xxxxxx

迁移语义见 app/dates.py：纯日期只解释为原业务日期、不编造时刻；带时区值保留原输入
并按业务时区换算业务日期；无法解析的旧值原样保留并标记待补证。
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="观测记录纯日期/带时区日期时间迁移为带格式版本")
    parser.add_argument("--db", help="SQLite 数据库路径（默认取 WORKBENCH_DB 或 runtime/workbench.sqlite3）")
    parser.add_argument("--business-timezone", default=None, help="业务时区，默认 Asia/Shanghai 或 BUSINESS_TIMEZONE")
    parser.add_argument("--dry-run", action="store_true", help="只预览迁移报告，不写入数据库与批次")
    parser.add_argument("--force", action="store_true", help="对已是新版本的行也重新解释")
    parser.add_argument("--list-batches", action="store_true", help="列出历史迁移批次后退出")
    parser.add_argument("--rollback", metavar="BATCH_ID", help="按迁移批次回滚日期格式")
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    if args.db:
        os.environ["WORKBENCH_DB"] = args.db

    from app.services.observation import ObservationService

    service = ObservationService()

    if args.list_batches:
        batches = service.migration_batches()
        print(json.dumps({"batches": batches}, ensure_ascii=False, indent=2))
        return 0

    if args.rollback:
        result = service.rollback_date_migration(args.rollback)
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0 if result.get("ok") else 2

    report = service.run_date_migration(
        dry_run=args.dry_run, force=args.force, tz_name=args.business_timezone,
    )
    # 控制台只打印摘要与每条关键结果；完整 before 快照已落 migration_batches 表。
    compact = {
        key: value for key, value in report.items()
        if key not in ("before", "items")
    }
    print(json.dumps(compact, ensure_ascii=False, indent=2))
    print("\n逐条结果：")
    for item in report.get("items", []):
        print(
            f"- [{item.get('status')}] {item.get('label')} "
            f"原输入={item.get('raw')!r} -> 业务日期={item.get('business_date')} "
            f"规范值={item.get('canonical')!r} {item.get('message', '')}"
        )
    if report["counts"]["unconvertible"]:
        print(
            "\n注意：存在无法转换的旧值，已原样保留并在仪器校准复核清单标记「待补证」，"
            "校准端可通过 /api/instrument/review-checklist/supplement 登记补证。"
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
