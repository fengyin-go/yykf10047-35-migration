# 实验记录协作台

实验室人员协同管理实验方案、试剂配制批次和观测记录，按项目归属核对实验结论。

界面使用 Vue 3 + Vite + TypeScript，服务使用 FastAPI（Python）。
两边各自独立启动，前端 dev server 已关掉自动打开页面，启动后按终端打印的地址手工打开。

## 目录结构

```text
.
├── frontend/                 Vue 3 + Vite + TypeScript 前端
│   ├── src/views/WorkbenchView.vue|tsx  全部模块共享工作台
│   ├── src/data/modules.ts              18个业务模块配置
│   ├── src/api/              统一请求封装
│   └── vite.config.ts        dev server 配置（open: false）
├── backend/                  FastAPI（Python） 后端
│   ├── app/routers/resource.py  通用查询/导出/登记/动作接口
│   ├── app/services/<key>.py    每个模块独立领域逻辑
│   ├── app/services/base.py     共享服务骨架
│   └── app/store.py          内存数据仓库与示例数据
├── .gitignore
└── docker-compose.yml
```

## 启动

### 后端

```bash
cd backend
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
./run.sh
```

健康检查：`curl http://127.0.0.1:8000/api/health`

### 前端

```bash
cd frontend
npm ci
npm run dev
```

前端默认监听 `http://127.0.0.1:5173/`，dev server 不会自动打开浏览器，
需要自己访问。`/api` 由 vite 代理到后端 `http://127.0.0.1:8000`。

## 业务模块

| 模块 | 目录 | 业务对象 | 主要字段 |
| --- | --- | --- | --- |
| 实验项目 | `project` | 实验项目 | 项目名称、立项日期、研究目标 |
| 实验方案 | `protocol` | 实验方案 | 方案编号、方案版本、适用范围 |
| 试剂配制 | `reagent` | 试剂配制 | 试剂名称、配制日期、批次编号 |
| 样本登记 | `sample` | 样本 | 样本编号、样本类型、采集日期 |
| 观测记录 | `observation` | 观测记录 | 观测时间、观测指标、测量数值 |
| 仪器校准 | `instrument` | 仪器校准 | 仪器名称、校准日期、校准结果 |
| 实验结论 | `conclusion` | 实验结论 | 结论编号、关联方案、结论摘要 |
| 偏差记录 | `deviation` | 偏差记录 | 偏差描述、发现时间、影响评估 |
| 温控日志 | `temperature` | 温控日志 | 记录时间、设定温度、实际温度 |
| 耗材领用 | `consumable` | 耗材领用 | 耗材名称、领用数量、领用日期 |
| 标本制作 | `specimen` | 标本制作 | 标本编号、来源样本、制作方法 |
| 培养监测 | `culture` | 培养监测 | 培养基批号、接种日期、生长状态 |
| 灭菌记录 | `sterilization` | 灭菌记录 | 灭菌方法、灭菌温度、持续时间 |
| 溶液标定 | `solution` | 溶液标定 | 溶液名称、标定日期、标定浓度 |
| 检测方法 | `method` | 检测方法 | 方法编号、方法来源、适用范围 |
| 方法验证 | `validation` | 方法验证 | 验证方法、验证参数、回收率值 |
| 废液处理 | `waste` | 废液处理 | 废液类型、产生日期、处理方式 |
| 安全巡检 | `safety` | 安全巡检 | 巡检日期、巡检区域、隐患描述 |
| 标准物质 | `reference` | 标准物质 | 物质名称、证书编号、定值日期 |
| 同行评审 | `review` | 同行评审 | 评审编号、评审意见、评审日期 |

## 约定

- 全部模块共享`frontend/src/views/WorkbenchView.vue|tsx`和一套资源路由。
- 各模块的校验和状态流转位于对应的服务文件中。
- 列表接口统一返回 `{ items, total, page, size }`，动作接口统一返回 `{ ok, message }`。
- 状态流转只允许在 `app/services` 里改，路由层不做业务判断。

## 观测日期格式迁移（S11）

观测记录的「观测时间」曾混用两种写法：旧登记页的纯日期（如 O88 的 `2026-06-30`）
与新登记页带时区的日期时间（如 O89 的 `2026-06-30T20:30:00Z`）。上线后统一迁移为
带格式版本，并把转换结果同步到「仪器校准复核清单」核对校准期限。

### 日期口径（不可混用）

- **纯日期**只解释为原业务日期（`业务日期=2026-06-30`，`观测时刻=null`，
  `未记录精确时刻=true`），**绝不编造精确观测时刻**；详情页会明确显示「未记录精确时刻」。
- **带时区日期时间**保留原始输入（`原始观测时间`），规范值按业务时区
  （默认 `Asia/Shanghai`，可用环境变量 `BUSINESS_TIMEZONE` 覆盖）格式化并换算业务日期：
  `2026-06-30T20:30:00Z` → 业务时区 `2026-07-01T04:30:00+08:00`，业务日期
  `2026-07-01`，因此 O89 不会被截串错误归到 O88 的 `2026-06-30` 业务日。
- **无法解析的旧值**不覆盖原 `观测时间`，原样保留并置 `日期状态=待补证`；
  校准复核清单据此展示原输入，校准端可登记补证材料或凭凭证确认业务日期。
- 每条记录都带 `原始观测时间 / 业务日期 / 业务时区 / 时刻精度 / 日期口径 / 口径说明 /
  日期格式版本 / 日期迁移批次` 等追溯字段；详情弹窗的「追查链」可从原输入一路追到
  解释口径、业务日期、规范值、迁移批次与仪器校准期限核对结果。

### 触发迁移与回滚

- 命令行（数据库升级步骤，支持 `--dry-run` / `--force` / `--list-batches` / `--rollback`）：

  ```bash
  cd backend
  .venv/bin/python migrate_observation_dates.py --dry-run
  .venv/bin/python migrate_observation_dates.py
  .venv/bin/python migrate_observation_dates.py --list-batches
  .venv/bin/python migrate_observation_dates.py --rollback <batch_id>
  ```

- HTTP 接口：
  - `POST /api/observation/date-migration/run`（body 可选 `{"dry_run": false, "force": false}`；
    别名 `POST /api/observation/migrate`、`/api/observation/migrate-dates`）
  - `GET  /api/observation/date-migration/status`（别名 `/api/observation/migration-status`）
  - `GET  /api/observation/date-migration/batches`
  - `POST /api/observation/date-migration/rollback`（body `{"batch_id": "..."}`）
  - `GET  /api/instrument/review-checklist`（别名 `/api/instrument/calibration-checklist`、
    `/api/observation/review-checklist`、`/api/observation/calibration-checklist`）
  - `POST /api/instrument/review-checklist/sync`（清单快照留痕）
  - `POST /api/instrument/review-checklist/supplement`
    （body `{"observation_id": 99, "evidence": "...", "confirmed_business_date": "2026-06-30"}`）

- 迁移是**幂等、非破坏**的：每批在 `migration_batches` 表保存受影响行的迁移前快照；
  回滚按批次恢复原「观测时间」并清除迁移口径键，**不删除任何记录**，迁移后登记的
  校准补证信息也保留。切换期间旧登记页提交的纯日期仍由 `POST /api/observation`
  正常接受并按同一口径落库（前端观测登记框同时接受 `YYYY-MM-DD` 与 ISO 日期时间）。

### 前端

观测记录页头部提供「日期格式迁移」「仪器校准复核清单」按钮；每行有「详情」入口，
详情弹窗展示口径徽章、完整追查链与校准期限核对；清单弹窗展示业务日期、原输入、
期限状态与补证表单。验收测试见 `backend/tests/test_date_migration.py`。

