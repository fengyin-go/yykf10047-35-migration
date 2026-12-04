"""观测时间口径解释与带格式版本归一。

业务背景（S11 日期格式迁移）：

* 旧登记页只写纯日期，例如 ``2026-06-30``（登记 O88）。纯日期只能解释为
  **原业务日期**，系统不得编造精确观测时刻。
* 新登记页写入带时区的日期时间，例如 ``2026-06-30T20:30:00Z``（登记 O89）。
  必须保留原始输入，并按**业务时区**（默认 Asia/Shanghai，UTC+8）换算可核对的
  业务日期：该值在业务时区是 ``2026-07-01 04:30:00+08:00``，业务日期为
  ``2026-07-01``，不能被截串错误归到 O88 的 ``2026-06-30`` 业务日。
* 无法解析的旧值原样保留，标记为待补证，供仪器校准复核清单据此补证。

本模块是纯函数，不依赖存储，便于服务层、迁移脚本和验收测试共用同一套口径。
"""
from __future__ import annotations

import os
import re
from dataclasses import dataclass, field
from datetime import date, datetime
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

#: 迁移后的日期格式版本标记，写入每条被归一的观测记录。
DATE_FORMAT_VERSION = "obs-date-format-v2"

#: 业务时区环境变量（两个名字都接受，便于部署与验收覆盖）。
BUSINESS_TZ_ENV = "BUSINESS_TIMEZONE"
BUSINESS_TZ_ENV_ALIAS = "BUSINESS_TZ"
DEFAULT_BUSINESS_TZ = "Asia/Shanghai"

#: 时刻精度编码与中文展示。
PRECISION_DATE = "day"          # 纯日期：只有业务日期，没有精确时刻
PRECISION_DATETIME = "datetime"  # 带（或按业务时区补全的）时刻
PRECISION_UNKNOWN = "unknown"    # 无法解析：保留原值待补证

PRECISION_LABELS = {
    PRECISION_DATE: "仅业务日期（未记录精确时刻）",
    PRECISION_DATETIME: "已记录精确时刻",
    PRECISION_UNKNOWN: "无法解析（保留原输入，待补证）",
}

#: 日期口径编码。
BASIS_PURE_DATE = "pure_date_as_business_day"
BASIS_AWARE_DATETIME = "aware_datetime_converted_to_business_tz"
BASIS_NAIVE_DATETIME = "naive_datetime_assumed_business_tz"
BASIS_UNPARSEABLE = "unparseable_original_preserved"

BASIS_TEXTS = {
    BASIS_PURE_DATE: "纯日期只解释为原业务日期，不编造精确观测时刻",
    BASIS_AWARE_DATETIME: "带时区时间保留原输入，并按业务时区换算业务日期",
    BASIS_NAIVE_DATETIME: "无时区时间按业务时区墙钟时间解释（口径已显式标注）",
    BASIS_UNPARSEABLE: "原值无法按日期/日期时间解析，原样保留并转校准补证",
}

_DATE_RE = re.compile(r"^\s*(\d{4})[-/](\d{1,2})[-/](\d{1,2})\s*$")


def resolve_business_tz(tz_name: str | None = None) -> ZoneInfo:
    """返回业务时区；未显式指定时读环境变量，再回退到 Asia/Shanghai。"""
    name = tz_name or os.environ.get(BUSINESS_TZ_ENV) or os.environ.get(BUSINESS_TZ_ENV_ALIAS) \
        or DEFAULT_BUSINESS_TZ
    try:
        return ZoneInfo(name)
    except ZoneInfoNotFoundError:
        # 部署镜像缺少 tzdata 时的最后兜底：中国业务默认 UTC+8。
        if name in ("Asia/Shanghai", "Asia/Chongqing", "PRC", "CST"):
            from datetime import timezone, timedelta

            return timezone(timedelta(hours=8), name)  # type: ignore[return-value]
        raise


def business_tz_name(tz_name: str | None = None) -> str:
    return (
        tz_name
        or os.environ.get(BUSINESS_TZ_ENV)
        or os.environ.get(BUSINESS_TZ_ENV_ALIAS)
        or DEFAULT_BUSINESS_TZ
    )


@dataclass
class InterpretedTime:
    """一条观测时间输入的解释结果。"""

    raw: str
    ok: bool
    kind: str  # date | datetime | datetime_naive | unparseable
    precision: str  # PRECISION_*
    basis: str  # BASIS_*
    tz_name: str
    business_date: str | None = None  # YYYY-MM-DD
    business_datetime: str | None = None  # 业务时区 ISO-8601
    local_clock: str | None = None  # HH:MM:SS，纯日期为 None
    canonical: str | None = None  # 写入「观测时间」的带格式规范值
    message: str = ""
    extra: dict[str, Any] = field(default_factory=dict)

    def provenance(self) -> dict[str, Any]:
        """生成要合并进观测记录的追溯字段（中文业务字段 + 兼容别名）。"""
        if not self.ok:
            return {
                "原始观测时间": self.raw,
                "原始输入": self.raw,
                "raw_value": self.raw,
                "业务日期": None,
                "业务时区": self.tz_name,
                "观测时刻": None,
                "时刻精度": PRECISION_LABELS[self.precision],
                "时刻精度码": self.precision,
                "记录精确时刻": False,
                "未记录精确时刻": True,
                "日期口径": self.basis,
                "口径说明": BASIS_TEXTS[self.basis],
                "日期格式版本": DATE_FORMAT_VERSION,
                "日期状态": "待补证",
                "日期解释消息": self.message,
            }
        is_date = self.kind == "date"
        return {
            "原始观测时间": self.raw,
            "原始输入": self.raw,
            "raw_value": self.raw,
            "业务日期": self.business_date,
            "业务时区": self.tz_name,
            "观测时刻": self.local_clock,
            "时刻精度": PRECISION_LABELS[self.precision],
            "时刻精度码": self.precision,
            "记录精确时刻": not is_date,
            "未记录精确时刻": is_date,
            "日期口径": self.basis,
            "口径说明": BASIS_TEXTS[self.basis],
            "日期格式版本": DATE_FORMAT_VERSION,
            "日期状态": "已格式化",
            "日期解释消息": self.message,
        }


def _parse_calendar_date(raw: str) -> date | None:
    match = _DATE_RE.match(raw)
    if not match:
        return None
    year, month, day = (int(part) for part in match.groups())
    try:
        return date(year, month, day)
    except ValueError:
        return None


def interpret_time_value(raw: Any, tz_name: str | None = None) -> InterpretedTime:
    """把任意旧值解释为带业务日期的规范结果。

    永远不抛异常：无法解析时返回 ``ok=False`` 且保留原值，由上层转待补证。
    """
    tz = resolve_business_tz(tz_name)
    tz_display = getattr(tz, "key", None) or tz_name or business_tz_name()
    original = "" if raw is None else str(raw)
    text = original.strip()

    if not text:
        return InterpretedTime(
            raw=original, ok=False, kind="unparseable", precision=PRECISION_UNKNOWN,
            basis=BASIS_UNPARSEABLE, tz_name=str(tz_display),
            message="观测时间为空，无法确定业务日期",
        )

    # 1) 纯日期：只能是原业务日期，禁止补时刻。
    calendar_day = _parse_calendar_date(text)
    if calendar_day is not None:
        day_iso = calendar_day.isoformat()
        return InterpretedTime(
            raw=original, ok=True, kind="date", precision=PRECISION_DATE,
            basis=BASIS_PURE_DATE, tz_name=str(tz_display),
            business_date=day_iso, business_datetime=None, local_clock=None,
            canonical=day_iso,
            message="纯日期按原业务日期保留，未编造精确时刻",
        )

    # 2) 日期时间（兼容结尾 Z 与空格分隔）。
    candidate = text
    if candidate.endswith(("Z", "z")):
        candidate = candidate[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(candidate)
    except ValueError:
        parsed = None

    if parsed is not None:
        if parsed.tzinfo is None:
            # 旧系统写入的无时区墙钟时间：显式按业务时区解释，口径留痕。
            local = parsed.replace(tzinfo=tz)
            basis = BASIS_NAIVE_DATETIME
        else:
            local = parsed.astimezone(tz)
            basis = BASIS_AWARE_DATETIME
        business_day = local.date().isoformat()
        clock = local.strftime("%H:%M:%S")
        canonical = local.isoformat(timespec="auto")
        return InterpretedTime(
            raw=original, ok=True,
            kind="datetime" if parsed.tzinfo is not None else "datetime_naive",
            precision=PRECISION_DATETIME, basis=basis, tz_name=str(tz_display),
            business_date=business_day, business_datetime=canonical,
            local_clock=clock, canonical=canonical,
            message=(
                f"按业务时区 {tz_display} 换算：业务日期 {business_day} "
                f"{clock}"
            ),
        )

    # 3) 无法转换：原值必须保留。
    return InterpretedTime(
        raw=original, ok=False, kind="unparseable", precision=PRECISION_UNKNOWN,
        basis=BASIS_UNPARSEABLE, tz_name=str(tz_display),
        message="不是受支持的纯日期或带时区日期时间，保留原输入待校准补证",
    )


def business_date_of(raw: Any, tz_name: str | None = None) -> str | None:
    """便捷入口：只取可核对业务日期；无法解析返回 None。"""
    result = interpret_time_value(raw, tz_name)
    return result.business_date if result.ok else None


def parse_deadline_date(value: Any) -> date | None:
    """解析校准日期/下次校准等期限字段（纯日期为主，兼容日期时间字符串）。"""
    if value is None:
        return None
    text = str(value).strip()
    if not text:
        return None
    day = _parse_calendar_date(text)
    if day is not None:
        return day
    try:
        parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
        return parsed.date()
    except ValueError:
        return None


def provenance_for(raw: Any, tz_name: str | None = None) -> dict[str, Any]:
    """返回可直接合并进记录的追溯字段。"""
    return interpret_time_value(raw, tz_name).provenance()


#: 迁移写入记录的全部追溯/口径键，回滚时按此集合清理。
PROVENANCE_KEYS = {
    "原始观测时间", "原始输入", "raw_value", "业务日期", "业务时区", "观测时刻",
    "时刻精度", "时刻精度码", "记录精确时刻", "未记录精确时刻", "日期口径",
    "口径说明", "日期格式版本", "日期状态", "日期解释消息",
    "日期迁移批次", "日期迁移时间", "迁移状态",
}

#: 校准补证相关键（回滚日期迁移时保留补证，不丢复核成果）。
SUPPLEMENT_KEYS = {"校准补证说明", "补证状态", "补证时间", "补证人", "补证记录", "补证业务日期"}
