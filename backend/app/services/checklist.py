"""仪器校准复核清单：把观测记录迁移后的业务日期与仪器校准期限对齐核对。

清单是观测日期迁移结果的**派生读模型**：每次读取都按最新记录重算，因此迁移完成
后清单天然同步；``sync_checklist`` 额外留存一份快照供复核留痕。无法解析的旧值
在清单中保留原输入并标记「待补证」，校准端可据此登记补证材料。
"""
from __future__ import annotations

from datetime import date, timedelta
from typing import Any

from app.dates import (
    interpret_time_value,
    parse_deadline_date,
)

CHECKLIST_MODULE = "instrument"
OBSERVATION_MODULE = "observation"
DUE_SOON_DAYS = 30


def _instrument_index(instrument_rows: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    """观测.仪器编号 沿用既有约定匹配 仪器.仪器名称（见 ObservationService.after_create）。"""
    index: dict[str, dict[str, Any]] = {}
    for row in instrument_rows:
        name = str(row.get("仪器名称") or "").strip()
        if name and name not in index:
            index[name] = row
    # 同时容忍把仪器编号直接写在仪器名称之外的字段里。
    for row in instrument_rows:
        for key in ("仪器编号", "设备编号", "编号"):
            code = str(row.get(key) or "").strip()
            if code and code not in index:
                index[code] = row
    return index


def _deadline_check(business_day: date | None, instrument: dict[str, Any] | None) -> dict[str, Any]:
    if business_day is None:
        return {
            "期限核对": "日期待补证",
            "期限状态码": "unparseable",
            "可核对": False,
            "核对说明": "观测时间无法解析，业务日期未知，需校准端凭原始登记补证后再核对期限",
        }
    if instrument is None:
        return {
            "期限核对": "未关联仪器",
            "期限状态码": "unlinked",
            "可核对": True,
            "核对说明": f"业务日期 {business_day.isoformat()} 可核对，但未找到对应仪器校准台账",
        }
    cal_day = parse_deadline_date(instrument.get("校准日期"))
    next_day = parse_deadline_date(instrument.get("下次校准"))
    if next_day is None:
        return {
            "期限核对": "缺少下次校准期限",
            "期限状态码": "no_deadline",
            "可核对": True,
            "核对说明": f"业务日期 {business_day.isoformat()}；仪器未登记下次校准日期",
        }
    delta = (next_day - business_day).days
    if delta < 0:
        return {
            "期限核对": "校准已超期",
            "期限状态码": "overdue",
            "可核对": True,
            "核对说明": (
                f"业务日期 {business_day.isoformat()} 晚于下次校准 {next_day.isoformat()}，"
                f"超期 {-delta} 天，需立即安排校准复核"
            ),
        }
    if delta <= DUE_SOON_DAYS:
        return {
            "期限核对": "临近到期",
            "期限状态码": "due_soon",
            "可核对": True,
            "核对说明": (
                f"业务日期 {business_day.isoformat()} 距下次校准 {next_day.isoformat()} 仅剩 {delta} 天"
            ),
        }
    note = f"业务日期 {business_day.isoformat()} 在下次校准 {next_day.isoformat()} 有效期内（余 {delta} 天）"
    if cal_day and business_day < cal_day:
        note += f"；注意观测早于本次校准日期 {cal_day.isoformat()}，请核对上一轮校准"
    return {"期限核对": "期限内", "期限状态码": "ok", "可核对": True, "核对说明": note}


def build_review_checklist(store: Any, *, tz_name: str | None = None) -> dict[str, Any]:
    observation_rows = store.rows(OBSERVATION_MODULE)
    instrument_rows = store.rows(CHECKLIST_MODULE)
    instruments = _instrument_index(instrument_rows)

    items: list[dict[str, Any]] = []
    summary = {
        "total": 0, "verifiable": 0, "unparseable": 0,
        "overdue": 0, "due_soon": 0, "within": 0, "unlinked": 0,
        "supplemented": 0, "pending_evidence": 0,
    }

    for row in observation_rows:
        raw = row.get("原始观测时间", row.get("观测时间"))
        interpreted = interpret_time_value(raw, tz_name)
        # 校准端补证确认的业务日期优先级最高（有凭证留痕），其次迁移口径派生值。
        confirmed_text = row.get("补证业务日期")
        business_day = parse_deadline_date(confirmed_text) if confirmed_text else None
        date_source = "校准补证确认" if business_day is not None else None
        if business_day is None:
            business_date_text = row.get("业务日期") or interpreted.business_date
            try:
                business_day = date.fromisoformat(str(business_date_text)[:10]) if business_date_text else None
            except ValueError:
                business_day = None
            if business_day is None and interpreted.ok and interpreted.business_date:
                business_day = date.fromisoformat(interpreted.business_date)
            if business_day is not None:
                date_source = "迁移口径派生"

        instrument_ref = str(row.get("仪器编号") or "").strip()
        instrument = instruments.get(instrument_ref)

        deadline = _deadline_check(business_day, instrument)

        supplement_status = row.get("补证状态") or (
            "已补证" if row.get("校准补证说明") else ("待补证" if not interpreted.ok else "无需补证")
        )
        if not interpreted.ok and supplement_status == "无需补证":
            supplement_status = "待补证"

        item = {
            "观测id": row.get("id"),
            "登记编号": row.get("登记编号") or f"O{row.get('id')}",
            "观测指标": row.get("观测指标", ""),
            "测量数值": row.get("测量数值", ""),
            "负责人": row.get("负责人", ""),
            "仪器编号": instrument_ref,
            "仪器名称": (instrument or {}).get("仪器名称", instrument_ref or "未登记仪器"),
            "校准结果": (instrument or {}).get("校准结果", ""),
            "校准日期": (instrument or {}).get("校准日期", ""),
            "下次校准": (instrument or {}).get("下次校准", ""),
            # 原输入与口径：校准端核对时可沿此追查。
            "原始输入": interpreted.raw,
            "规范观测时间": row.get("观测时间", interpreted.canonical),
            "业务日期": business_day.isoformat() if business_day else None,
            "日期来源": date_source or "无法确定",
            "业务时区": row.get("业务时区") or interpreted.tz_name,
            "观测时刻": row.get("观测时刻") or interpreted.local_clock,
            "时刻精度": row.get("时刻精度") or "",
            "时刻精度码": row.get("时刻精度码") or interpreted.precision,
            "未记录精确时刻": bool(row.get("未记录精确时刻", interpreted.precision == "day")),
            "日期口径": row.get("日期口径") or interpreted.basis,
            "口径说明": row.get("口径说明") or "",
            "迁移批次": row.get("日期迁移批次"),
            "日期状态": row.get("日期状态") or ("已格式化" if interpreted.ok else "待补证"),
            "补证状态": supplement_status,
            "校准补证说明": row.get("校准补证说明", ""),
            "补证业务日期": row.get("补证业务日期"),
            "补证人": row.get("补证人", ""),
            "补证时间": row.get("补证时间", ""),
            **deadline,
        }
        items.append(item)

        summary["total"] += 1
        if deadline["可核对"]:
            summary["verifiable"] += 1
        if deadline["期限状态码"] == "unparseable":
            summary["unparseable"] += 1
        elif deadline["期限状态码"] == "overdue":
            summary["overdue"] += 1
        elif deadline["期限状态码"] == "due_soon":
            summary["due_soon"] += 1
        elif deadline["期限状态码"] == "ok":
            summary["within"] += 1
        elif deadline["期限状态码"] == "unlinked":
            summary["unlinked"] += 1
        if supplement_status == "已补证":
            summary["supplemented"] += 1
        elif supplement_status == "待补证":
            summary["pending_evidence"] += 1

    # 待补证/超期排在前面，方便复核员先处理风险项。
    rank = {"unparseable": 0, "overdue": 1, "due_soon": 2, "unlinked": 3,
            "no_deadline": 4, "ok": 5}
    items.sort(key=lambda item: (rank.get(item["期限状态码"], 9), str(item["登记编号"])))

    tz_display = tz_name or (items[0]["业务时区"] if items else "Asia/Shanghai")
    return {
        "title": "仪器校准复核清单（观测业务日期核对）",
        "business_timezone": tz_display,
        "generated_at": _now(),
        "summary": summary,
        "items": items,
    }


def supplement_observation(
    store: Any,
    observation_id: int,
    evidence: str,
    *,
    confirmed_business_date: str | None = None,
    reviewer: str | None = None,
) -> tuple[dict[str, Any] | None, str]:
    """校准端对一条观测（尤其无法转换的旧值）登记补证材料。"""
    from app.services.date_migration import now_iso

    evidence = (evidence or "").strip()
    if not evidence and not confirmed_business_date:
        return None, "补证材料不能为空：请保留原输入并说明核对依据"

    confirmed_day = None
    if confirmed_business_date:
        confirmed_day = parse_deadline_date(confirmed_business_date)
        if confirmed_day is None:
            return None, f"补证业务日期格式无法识别：{confirmed_business_date}（应为 YYYY-MM-DD）"

    with store.edit(OBSERVATION_MODULE):
        row = store.find(OBSERVATION_MODULE, observation_id)
        if row is None:
            return None, f"观测记录 {observation_id} 不存在或已归档"
        row["校准补证说明"] = evidence
        row["补证状态"] = "已补证"
        row["补证人"] = (reviewer or row.get("负责人") or "校准复核员")
        row["补证时间"] = now_iso()
        history = row.get("补证记录")
        if not isinstance(history, list):
            history = []
        history.append({
            "evidence": evidence,
            "confirmed_business_date": confirmed_day.isoformat() if confirmed_day else None,
            "reviewer": row["补证人"],
            "at": row["补证时间"],
        })
        row["补证记录"] = history
        if confirmed_day is not None:
            # 复核员凭纸质/仪器原始凭证确认的业务日期，作为补证结论落账；
            # 原输入与原口径仍保留，不覆盖「原始观测时间」。
            row["业务日期"] = confirmed_day.isoformat()
            row["补证业务日期"] = confirmed_day.isoformat()
            row["日期状态"] = "补证已确认"
            row["未记录精确时刻"] = True
    checklist = build_review_checklist(store)
    item = next((i for i in checklist["items"] if i["观测id"] == observation_id), None)
    return item, f"观测记录 {observation_id} 的校准补证已登记"


def sync_checklist(store: Any) -> dict[str, Any]:
    """重算清单并保存同步快照，返回清单与快照编号。"""
    checklist = build_review_checklist(store)
    checklist["synced_at"] = _now()
    snapshot_id = store.save_checklist_snapshot(checklist)
    return {"snapshot_id": snapshot_id, "checklist": checklist}


def _now() -> str:
    from datetime import datetime, timezone

    return datetime.now(timezone.utc).isoformat(timespec="seconds")
