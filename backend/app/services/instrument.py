"""仪器校准领域服务：字段、状态和动作来自业务配置，数据处理骨架由基类复用。

S11  additionally 持有「仪器校准复核清单」：把观测记录日期迁移的结果（业务日期、
时刻精度、原输入与口径）与仪器校准/下次校准期限对齐，供复核员核对期限并对
无法转换的旧值登记补证。
"""
from __future__ import annotations

from typing import Any

from app.services.base import BaseModuleService
from app.services.checklist import (
    build_review_checklist,
    supplement_observation,
    sync_checklist,
)


class InstrumentService(BaseModuleService):
    MODULE = "instrument"
    ENTITY = "仪器校准"
    OPERATION_TERM = "校准确认"
    ACTION_HOLD = None
    LIST_FIELDS = ["仪器名称", "校准日期", "校准结果", "下次校准", "负责人", "附注"]
    REQUIRED_FIELDS = ["仪器名称", "校准日期", "校准结果"]
    STATUS_ORDER = ["草稿", "待确认", "已确认", "已撤回"]
    ACTION_RULES = {"校准确认": "已确认", "提交确认": "待确认", "撤回记录": "已撤回"}
    NEGATIVE_ACTIONS = ["撤回记录"]

    def review_checklist(self, *, tz_name: str | None = None) -> dict[str, Any]:
        """实时生成仪器校准复核清单（迁移结果的同步读模型）。"""
        return build_review_checklist(self._store(), tz_name=tz_name)

    def sync_review_checklist(self) -> dict[str, Any]:
        """重算清单并留存同步快照。"""
        return sync_checklist(self._store())

    def supplement_review_item(
        self,
        observation_id: int,
        evidence: str,
        *,
        confirmed_business_date: str | None = None,
        reviewer: str | None = None,
    ) -> tuple[dict[str, Any] | None, str]:
        """校准端对清单中的观测项（含无法转换的旧值）补证。"""
        return supplement_observation(
            self._store(), observation_id, evidence,
            confirmed_business_date=confirmed_business_date, reviewer=reviewer,
        )

    @staticmethod
    def _store():
        from app.store import store

        return store
