"""S11 验收测试：观测记录纯日期/带时区日期时间迁移与校准复核联动。

覆盖任务书的四个验收场景：
1. 一笔纯日期旧记录迁移后，详情仍表明未记精确时刻；
2. O89（2026-06-30T20:30:00Z）按业务时区 Asia/Shanghai 核对为 2026-07-01，
   不会被错误归到 O88（2026-06-30）的业务日；
3. 切换途中从旧登记页口径提交纯日期，重开后读到一条且校准清单可核对对应日期；
4. 无法转换的旧值保留原输入，校准端可补证，按批次回滚不丢旧记录。

每个测试使用独立临时 SQLite，并把服务层引用的全局 store 替换为临时实例。
"""
from __future__ import annotations

import json

import pytest

from app.dates import interpret_time_value
from app.services.instrument import InstrumentService
from app.services.observation import ObservationService
from app.store import Store


@pytest.fixture
def store(tmp_path, monkeypatch):
    """每个测试一个独立 SQLite 库，并把服务层使用的全局 store 指向它。"""
    fresh = Store(tmp_path / "s11-observation.sqlite3")
    monkeypatch.setattr("app.store.store", fresh)
    monkeypatch.setattr("app.services.base.store", fresh)
    return fresh


@pytest.fixture
def obs(store):
    return ObservationService()


@pytest.fixture
def instrument(store):
    return InstrumentService()


def _legacy_unparseable(store, row_id: int = 99, code: str = "O99",
                        value: str = "某个无法解析的旧值") -> dict:
    row = {
        "id": row_id,
        "status": "草稿",
        "pending": True,
        "abnormal": False,
        "登记编号": code,
        "观测时间": value,
        "观测指标": f"{code} 指标",
        "测量数值": "1.0",
        "仪器编号": "气相色谱仪 GC-2030",
        "负责人": "复核员",
        "附注": "存量旧登记",
    }
    with store.edit("observation"):
        store.rows("observation").append(row)
    return row


class TestDateInterpretation:
    def test_pure_date_is_business_day_without_time(self):
        result = interpret_time_value("2026-06-30", "Asia/Shanghai")
        assert result.ok and result.kind == "date"
        assert result.business_date == "2026-06-30"
        assert result.local_clock is None and result.canonical == "2026-06-30"
        assert result.provenance()["未记录精确时刻"] is True

    def test_utc_datetime_converts_to_next_business_day_in_shanghai(self):
        result = interpret_time_value("2026-06-30T20:30:00Z", "Asia/Shanghai")
        assert result.ok
        assert result.business_date == "2026-07-01"
        assert result.local_clock == "04:30:00"
        assert result.canonical == "2026-07-01T04:30:00+08:00"
        assert result.raw == "2026-06-30T20:30:00Z"

    def test_unparseable_keeps_raw(self):
        result = interpret_time_value("纸质单：六月三十日", "Asia/Shanghai")
        assert not result.ok and result.precision == "unknown"
        assert result.business_date is None
        prov = result.provenance()
        assert prov["原始观测时间"] == "纸质单：六月三十日"
        assert prov["日期状态"] == "待补证"


class TestMigrationScenarios:
    def test_scenario_a_pure_date_migration_shows_no_precise_time(self, store, obs):
        # 种子库中 id=4 即旧登记 O88（纯日期 2026-06-30，未迁移形态）。
        assert store.find("observation", 4)["登记编号"] == "O88"
        assert "日期格式版本" not in store.find("observation", 4)

        report = obs.run_date_migration()
        assert report["counts"]["unconvertible"] == 0
        assert report["counts"]["migrated"] >= 5

        detail = obs.get_entry(4)
        assert detail["登记编号"] == "O88"
        assert detail["观测时间"] == "2026-06-30"
        assert detail["业务日期"] == "2026-06-30"
        assert detail["观测时刻"] is None
        assert detail["未记录精确时刻"] is True
        assert "未记录精确时刻" in json.dumps(detail, ensure_ascii=False)
        # 原输入与所用口径可追查
        assert detail["原始观测时间"] == "2026-06-30"
        assert detail["日期口径"] == "pure_date_as_business_day"
        assert len(detail["追溯链"]) >= 6
        assert any("原业务日期" in (step["内容"] + step["说明"]) for step in detail["追溯链"])

    def test_scenario_b_o89_business_day_not_merged_into_o88(self, store, obs, instrument):
        assert store.find("observation", 5)["登记编号"] == "O89"
        obs.run_date_migration()

        o88 = obs.get_entry(4)
        o89 = obs.get_entry(5)
        assert o88["业务日期"] == "2026-06-30"
        assert o89["业务日期"] == "2026-07-01"
        assert o89["业务日期"] != o88["业务日期"]
        assert o89["原始观测时间"] == "2026-06-30T20:30:00Z"
        assert o89["观测时刻"] == "04:30:00"

        checklist = instrument.review_checklist()
        by_code = {item["登记编号"]: item for item in checklist["items"]}
        assert by_code["O88"]["业务日期"] == "2026-06-30"
        assert by_code["O89"]["业务日期"] == "2026-07-01"
        assert by_code["O88"]["期限状态码"] == "ok"
        assert by_code["O89"]["期限状态码"] == "ok"
        # 转换结果同步到清单并可留快照
        sync = instrument.sync_review_checklist()
        assert sync["snapshot_id"]
        assert store.latest_checklist_snapshot()["items"]

    def test_scenario_c_old_page_pure_date_submission_during_cutover(self, store, obs, instrument):
        obs.run_date_migration()

        entry, missing = obs.create_entry({
            "观测时间": "2026-06-30",
            "观测指标": "旧页面迟到的纯日期观察",
            "测量数值": "12.4",
            "仪器编号": "气相色谱仪 GC-2030",
            "负责人": "复核员",
        })
        assert entry is not None and missing == []
        new_id = entry["id"]

        # 重开列表/详情：恰好读到这一条新观察
        items, total = obs.list_entries(page=1, size=200)
        late = [r for r in items if r.get("观测指标") == "旧页面迟到的纯日期观察"]
        assert total >= 1 and len(late) == 1
        detail = obs.get_entry(new_id)
        assert detail["业务日期"] == "2026-06-30"
        assert detail["未记录精确时刻"] is True
        assert detail["日期登记来源"].startswith("纯日期")

        # 校准清单可按对应日期核对期限
        checklist = instrument.review_checklist()
        item = next(i for i in checklist["items"] if i["观测id"] == new_id)
        assert item["业务日期"] == "2026-06-30"
        assert item["可核对"] is True
        assert item["仪器名称"] == "气相色谱仪 GC-2030"
        assert item["期限核对"] == "期限内"

    def test_scenario_d_unconvertible_preserved_supplement_and_rollback(self, store, obs, instrument):
        legacy = _legacy_unparseable(store)
        original = legacy["观测时间"]

        report = obs.run_date_migration()
        bad = obs.get_entry(99)
        assert bad["观测时间"] == original            # 原值不被覆盖
        assert bad["原始观测时间"] == original         # 原输入保留
        assert bad["日期状态"] == "待补证"
        assert bad["业务日期"] is None

        checklist = instrument.review_checklist()
        item = next(i for i in checklist["items"] if i["观测id"] == 99)
        assert item["期限状态码"] == "unparseable"
        assert item["原始输入"] == original

        # 校准端据此补证：先补材料，再凭凭证确认业务日期
        supplemented, msg = instrument.supplement_review_item(
            99, "核对纸质原始登记单：业务日期 2026-06-30，无时刻记录", reviewer="校准员林岚")
        assert supplemented is not None and supplemented["补证状态"] == "已补证", msg
        confirmed, msg = instrument.supplement_review_item(
            99, "凭原始凭证确认", confirmed_business_date="2026-06-30")
        assert confirmed is not None and confirmed["业务日期"] == "2026-06-30", msg

        # 按批次回滚：记录与原输入都在，补证不丢
        rollback = obs.rollback_date_migration(report["batch_id"])
        assert rollback["ok"] and rollback["restored"] >= 1
        after = store.find("observation", 99)
        assert after is not None
        assert after["观测时间"] == original
        assert "日期口径" not in after
        assert after["补证状态"] == "已补证"
        assert after["补证业务日期"] == "2026-06-30"
        checklist_after = instrument.review_checklist()
        item_after = next(i for i in checklist_after["items"] if i["观测id"] == 99)
        assert item_after["业务日期"] == "2026-06-30"
        assert item_after["日期来源"] == "校准补证确认"

        # 批次审计轨迹含回滚标记，旧记录总数不减少
        assert store.get_migration_batch(report["batch_id"])["rolled_back_at"]
        assert len(store.rows("observation")) >= 6

    def test_migration_is_idempotent_and_dry_run_does_not_write(self, store, obs):
        total = len(store.rows("observation"))
        first = obs.run_date_migration()
        assert first["counts"]["migrated"] == total
        second = obs.run_date_migration()
        assert second["counts"]["migrated"] == 0
        assert second["counts"]["already_current"] == total

        dry = obs.run_date_migration(dry_run=True)
        assert dry["dry_run"] is True
        assert "before" not in dry
        # dry-run 不产生新批次
        assert len(obs.migration_batches()) == 2

    def test_rollback_unknown_batch_reported(self, obs):
        result = obs.rollback_date_migration("not-a-real-batch")
        assert result["ok"] is False

    def test_http_contract_fields_via_service_detail(self, store, obs):
        """详情接口消费的行结构包含复核员需要的全部追溯字段。"""
        obs.run_date_migration()
        detail = obs.get_entry(4)
        for key in ("观测时间", "原始观测时间", "业务日期", "业务时区", "时刻精度",
                    "时刻精度码", "日期口径", "口径说明", "日期格式版本",
                    "日期迁移批次", "追溯链", "校准复核"):
            assert key in detail, key
        assert detail["校准复核"]["登记编号"] == "O88"


class TestHttpApi:
    """通过真实 FastAPI 路由验证验收脚本会走的 HTTP 契约（需要 httpx）。"""

    def test_http_four_scenarios(self, store):
        pytest.importorskip("httpx")
        from fastapi.testclient import TestClient

        from app.main import app

        with TestClient(app) as client:
            r = client.post("/api/observation/date-migration/run", json={})
            assert r.status_code == 200 and r.json()["counts"]["migrated"] == 5
            batch_id = r.json()["batch_id"]

            o88 = client.get("/api/observation/4").json()
            o89 = client.get("/api/observation/5").json()
            assert o88["业务日期"] == "2026-06-30" and o88["未记录精确时刻"] is True
            assert o89["业务日期"] == "2026-07-01"
            assert o89["原始观测时间"] == "2026-06-30T20:30:00Z"

            checklist = client.get("/api/instrument/review-checklist").json()
            codes = {i["登记编号"]: i for i in checklist["items"]}
            assert codes["O88"]["业务日期"] == "2026-06-30"
            assert codes["O89"]["业务日期"] == "2026-07-01"

            # 切换途中旧登记页纯日期提交
            created = client.post("/api/observation", json={"values": {
                "观测时间": "2026-06-30", "观测指标": "HTTP 旧页纯日期", "测量数值": "1",
                "仪器编号": "气相色谱仪 GC-2030"}}).json()
            assert created["ok"]
            new_id = created["entry"]["id"]
            reopened = client.get(f"/api/observation/{new_id}").json()
            assert reopened["业务日期"] == "2026-06-30"
            cl = client.get("/api/instrument/review-checklist").json()
            item = next(i for i in cl["items"] if i["观测id"] == new_id)
            assert item["业务日期"] == "2026-06-30" and item["可核对"]

            # 无法转换值保留原输入 + 补证 + 回滚不丢
            bad = client.post("/api/observation", json={"values": {
                "观测时间": "坏值@@@", "观测指标": "x", "测量数值": "1"}}).json()
            bad_id = bad["entry"]["id"]
            client.post("/api/observation/date-migration/run", json={})
            bad_detail = client.get(f"/api/observation/{bad_id}").json()
            assert bad_detail["观测时间"] == "坏值@@@"
            sup = client.post("/api/instrument/review-checklist/supplement", json={
                "observation_id": bad_id, "evidence": "凭纸质单补证",
                "confirmed_business_date": "2026-06-30"}).json()
            assert sup["ok"] and sup["entry"]["补证状态"] == "已补证"

            rb = client.post("/api/observation/date-migration/rollback",
                             json={"batch_id": batch_id}).json()
            assert rb["ok"] and rb["restored"] == 5
            assert client.get("/api/observation/4").json()["观测时间"] == "2026-06-30"
            assert client.get("/api/observation/5").json()["观测时间"] == "2026-06-30T20:30:00Z"
            assert client.get("/api/observation").json()["total"] >= 7
