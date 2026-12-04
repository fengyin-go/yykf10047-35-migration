"""观测记录领域服务：字段、状态和动作来自业务配置，数据处理骨架由基类复用。

S11 日期口径：所有进入系统的「观测时间」（无论新页面还是切换期间旧登记页的
纯日期）都经过 ``app.dates`` 同一套解释：纯日期只登记业务日期、不编造时刻；
带时区值保留原输入并按业务时区换算业务日期；无法解析的旧值保留原值待补证。
存量混用数据通过 ``run_date_migration`` 迁移，批次快照支持回滚。
"""
from __future__ import annotations

from typing import Any

from app.dates import interpret_time_value
from app.services.base import BaseModuleService
from app.services import date_migration
from app.services.checklist import build_review_checklist


class ObservationService(BaseModuleService):
    MODULE = "observation"
    ENTITY = "观测记录"
    OPERATION_TERM = "记录确认"
    ACTION_HOLD = None
    LIST_FIELDS = ["观测时间", "观测指标", "测量数值", "仪器编号", "负责人", "附注"]
    REQUIRED_FIELDS = ["观测时间", "观测指标", "测量数值"]
    STATUS_ORDER = ["草稿", "待确认", "已确认", "已撤回"]
    ACTION_RULES = {"记录确认": "已确认", "提交确认": "待确认", "撤回记录": "已撤回"}
    NEGATIVE_ACTIONS = ["撤回记录"]

    # ---- 登记入口：旧登记页的纯日期在切换期间仍按同一口径接受 ----

    def after_create(self, entry: dict[str, Any]) -> None:
        self.normalize_entry_dates(entry, source="create")
        self._check_instrument_calibration(entry)

    def normalize_entry_dates(self, entry: dict[str, Any], *, source: str = "create") -> dict[str, Any]:
        """按统一口径解释并落盘一条观测的时间字段，返回解释结果。"""
        interpreted = interpret_time_value(entry.get("观测时间"))
        entry.update(interpreted.provenance())
        entry["观测时间"] = interpreted.canonical if interpreted.ok else interpreted.raw
        # 新登记（含切换期间旧页面提交的纯日期）不是存量迁移批次。
        entry.setdefault("迁移状态", "新登记" if source == "create" else entry.get("迁移状态", ""))
        entry["日期登记来源"] = {
            "date": "纯日期（旧登记页口径，仅业务日期）",
            "datetime": "带时区日期时间",
            "datetime_naive": "无时区日期时间（按业务时区解释）",
            "unparseable": "无法解析（保留原输入待补证）",
        }.get(interpreted.kind, interpreted.kind)
        return interpreted

    def _check_instrument_calibration(self, entry: dict[str, Any]) -> None:
        """沿用既有联动：观测业务日期晚于仪器校准日期时标记异常并登记偏差草稿。"""
        from app.store import store
        from app.dates import parse_deadline_date

        inst_id = entry.get("仪器编号", "")
        observation_day = parse_deadline_date(entry.get("业务日期") or entry.get("观测时间"))
        for row in store.rows("instrument"):
            if row.get("仪器名称", "") == inst_id:
                calibration_day = parse_deadline_date(row.get("校准日期"))
                if observation_day is not None and calibration_day is not None \
                        and calibration_day < observation_day:
                    entry["abnormal"] = True
                    dr = store.rows("deviation")
                    did = max((int(r.get("id", 0)) for r in dr), default=0) + 1
                    dr.append({"id": did, "偏差描述": f"仪器{inst_id}校准过期后仍在使用",
                        "发现时间": entry.get("业务日期") or entry.get("观测时间"),
                        "影响评估": "数据可信度下降",
                        "纠正措施": "重新校准后复测", "负责人": entry.get("负责人", ""),
                        "附注": "", "status": "草稿", "pending": True, "abnormal": False})
                break

    # ---- 详情：打开即可见精确时刻是否记录，并可沿登记追查原输入与口径 ----

    def get_entry(self, entry_id: int) -> dict[str, Any] | None:
        entry = self.get_raw_entry(entry_id)
        if entry is None:
            return None
        return self.build_detail(entry)

    def get_raw_entry(self, entry_id: int) -> dict[str, Any] | None:
        from app.store import store

        return store.find(self.MODULE, entry_id)

    def build_detail(self, entry: dict[str, Any]) -> dict[str, Any]:
        detail = dict(entry)
        live_interpretation = None
        if not detail.get("日期格式版本"):
            # 尚未跑迁移的旧行：详情按现行口径实时解释，保证复核员随时能读业务日期。
            live_interpretation = interpret_time_value(detail.get("观测时间"))
            detail.update(live_interpretation.provenance())
            detail["实时口径解释"] = True
        checklist = build_review_checklist(self._store())
        detail["校准复核"] = next(
            (item for item in checklist["items"] if item["观测id"] == detail.get("id")),
            None,
        )
        detail["追溯链"] = self.trace_chain(detail, live_interpretation)
        return detail

    def trace_chain(self, detail: dict[str, Any], live: Any = None) -> list[dict[str, str]]:
        """把「原输入 → 解释口径 → 业务日期 → 规范值 → 迁移批次 → 校准核对」串成追查链。"""
        interpreted = live or interpret_time_value(detail.get("原始观测时间", detail.get("观测时间")))
        chain: list[dict[str, str]] = [
            {"步骤": "1. 观测登记原输入", "内容": str(detail.get("原始观测时间")
             if detail.get("原始观测时间") is not None else detail.get("观测时间", "")),
             "说明": "旧登记页/新登记页提交的原始字符串，迁移与切换后均保留"},
            {"步骤": "2. 日期解释口径", "内容": str(detail.get("口径说明") or interpreted.message),
             "说明": f"口径编码：{detail.get('日期口径') or interpreted.basis}；业务时区：{detail.get('业务时区') or interpreted.tz_name}"},
            {"步骤": "3. 实际业务日期", "内容": str(detail.get("业务日期") or interpreted.business_date or "无法确定"),
             "说明": "纯日期即原业务日期；带时区值按业务时区换算，不按 UTC 截串"},
        ]
        if detail.get("未记录精确时刻") or interpreted.precision == "day":
            chain.append({"步骤": "4. 精确观测时刻", "内容": "未记录精确时刻",
                          "说明": "纯日期不得编造时分秒；如需时刻请凭原始记录补证"})
        else:
            chain.append({"步骤": "4. 精确观测时刻",
                          "内容": f"{detail.get('业务日期') or interpreted.business_date} "
                                  f"{detail.get('观测时刻') or interpreted.local_clock or ''}".strip(),
                          "说明": "业务时区墙钟时间，与原始带时区输入可互相核对"})
        chain.append({
            "步骤": "5. 带格式规范值",
            "内容": str(detail.get("观测时间", "")),
            "说明": f"格式版本 {detail.get('日期格式版本', '未迁移')}",
        })
        if detail.get("日期迁移批次"):
            chain.append({"步骤": "6. 存量迁移批次",
                          "内容": f"{detail['日期迁移批次']}（{detail.get('日期迁移时间', '')}）",
                          "说明": f"迁移状态：{detail.get('迁移状态', '')}；批次快照可回滚且不丢记录"})
        else:
            chain.append({"步骤": "6. 登记通道", "内容": str(detail.get("日期登记来源") or "切换后登记"),
                           "说明": "切换期间旧格式请求同样被接受并按统一口径解释"})
        cal = detail.get("校准复核")
        if cal:
            chain.append({"步骤": "7. 仪器校准期限核对",
                         "内容": f"{cal.get('仪器名称')}：{cal.get('期限核对')}（下次校准 {cal.get('下次校准') or '未登记'}）",
                         "说明": cal.get("核对说明", "")})
        return chain

    @staticmethod
    def _store():
        from app.store import store

        return store

    # ---- 存量迁移 / 状态 / 回滚 ----

    def run_date_migration(self, *, dry_run: bool = False, force: bool = False,
                           tz_name: str | None = None) -> dict[str, Any]:
        return date_migration.run_migration_with_store(
            self._store(), tz_name=tz_name, dry_run=dry_run, force=force,
        )

    def migration_status(self) -> dict[str, Any]:
        return date_migration.migration_status_with_store(self._store())

    def rollback_date_migration(self, batch_id: str) -> dict[str, Any]:
        return date_migration.rollback_with_store(self._store(), batch_id)

    def migration_batches(self) -> list[dict[str, Any]]:
        return self._store().list_migration_batches()
