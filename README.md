# crm_opportunity — 招商商机表模型与 Alembic 迁移

会员空间平台 CRM 核心对象之一：招商（会员招募）商机表 `crm_opportunity`。
本仓库只包含本工单范围：SQLAlchemy 2 模型、Alembic 迁移（0001 基线桩表 + 0002 商机表）、
约束/索引测试与本文档。不含 HTTP API、权限与前端。所有演示数据均为虚构。

## 1. 目录结构

```
crm/
  db.py                     引擎与会话工厂、命名约定、DSN 环境变量
  enums.py                  MembershipTier / OpportunityStage / SpaceType / LostReason
  models/                   CommonColumns、Company、Lead、Interaction、Opportunity
  migrations/               Alembic 环境与 0001/0002 两个版本
scripts/
  inspect_schema.py         打印列、类型、约束、索引（取证用）
  explain_demo.py           造 2 万行虚拟数据并跑 EXPLAIN
  collect_evidence.py       一次跑完升级/检查/降级/EXPLAIN/pytest/离线契约测试并落 evidence/
tests/                      37 个 pytest 用例：26 个 live PG16 用例 + 11 个离线契约用例
evidence/                   上述脚本产出的真实日志（正文数字均出自这里）
```

## 2. 环境与依赖

- Python 3.11+（实测 3.11.9）
- PostgreSQL 16（实测 16.16），需要 `gen_random_uuid()`（PG13+ 内置，依赖 pgcrypto 扩展亦可）
- 依赖见 `requirements.txt`：SQLAlchemy 2.0.36、alembic 1.14.0、psycopg 3.2.3、pytest 8.4.2

```bash
python -m pip install -r requirements.txt
```

## 3. 配置（只从环境变量读取）

| 变量 | 必填 | 说明 |
| --- | --- | --- |
| `PG16_URL` | live 测试/迁移：是；离线契约测试：否 | SQLAlchemy DSN，示例（打码）：`postgresql+psycopg://***@***:5433/***` |
| `PG16_SCHEMA` | 否 | 迁移/脚本固定使用的 schema；不设则用连接默认 schema |

`alembic.ini` 里不写连接串，`crm/migrations/env.py` 从 `PG16_URL` 读取，
并把搜索路径收敛到 `PG16_SCHEMA`（不挂 `public`）。原因是宿主库可能是共享库：
`public` 下别人的表会被 autogenerate 当成「应删除的表」，产生假漂移。

收敛方式不依赖 libpq 的 `options=-csearch_path=...` 连接参数（部分驱动/环境不会转发它）：
`crm/db.py` 的 `make_engine(dsn, schema)` 在引擎的 SQLAlchemy `begin` 事件里，对每个新事务
（`engine.begin()`、`engine.connect()` 的 autobegin、ORM `Session`）先执行
`SET LOCAL search_path TO "<schema>"`，紧接着用 `SELECT current_schema()` 校验；返回值不等于
目标 schema 就抛 `RuntimeError`（带期望值与实际值），不会静默落到 `public` 或返回空表集合。
`SET LOCAL` 随事务提交/回滚失效，连接归还连接池后不会泄漏 schema，下一次事务会重新设置并校验。
`crm/migrations/env.py` 的 `version_table_schema` 与 `config.attributes["schema"]` 机制保持不变，
CLI 在线迁移同样经 `make_engine(..., target_schema())`。

测试不使用共享 schema：每个测试用例自建 `ch2771_<随机后缀>` schema，`MigrationHarness` 复用同一个
`make_engine`，fixture 建好 schema 后先调用 `verify_schema()` 确认 `current_schema()` 等于本夹具 schema，
再用真实 Alembic 迁移；结束时 `DROP ... CASCADE`。

## 4. 数据模型

### 4.1 公共字段（`CommonColumns`，所有业务表共用）

| 列 | 类型 | 空 | 默认 | 说明 |
| --- | --- | --- | --- | --- |
| `id` | uuid | 否 | `gen_random_uuid()` | 主键 |
| `org_id` | uuid | 否 | — | 租户隔离；所有索引第一列 |
| `site_id` | uuid | 是 | — | 所属场地/门店 |
| `created_at` | timestamptz | 否 | `now()` | 创建时间 |
| `created_by` | uuid | 是 | — | 创建人 |
| `updated_at` | timestamptz | 否 | `now()` | 更新时间（ORM `onupdate`） |
| `deleted_at` | timestamptz | 是 | — | 软删除；应用不做物理删除 |

### 4.2 业务字段

| 列 | 类型 | 空 | 默认 | 说明 |
| --- | --- | --- | --- | --- |
| `company_id` | uuid | 否 | — | 会员企业，外键 `crm_company.id` |
| `lead_id` | uuid | 是 | — | 来源线索，外键 `crm_lead.id` |
| `name` | varchar(100) | 否 | — | 商机名称 |
| `owner_user_id` | uuid | 否 | — | 招商负责人；用户目录属其他工单，故不建外键 |
| `stage` | varchar(20) | 否 | `'discovery'` | 阶段，见 4.3 |
| `stage_changed_at` | timestamptz | 否 | `now()` | 进入当前阶段的时间 |
| `expected_first_year_amount_fen` | bigint | 是 | — | 预计首年金额（分），`>=0` |
| `membership_tier` | varchar(20) | 是 | — | 意向会籍档位，见 4.4 |
| `space_type` | varchar(20) | 是 | — | 空间需求类型，见 4.5 |
| `seats_needed` | integer | 是 | — | 需求工位数，`>=0` |
| `area_sqm` | numeric(8,2) | 是 | — | 需求面积（平方米），`>=0` |
| `expected_move_in_date` | date | 是 | — | 期望入驻日期 |
| `expected_close_date` | date | 是 | — | 预计成交日期 |
| `win_probability` | smallint | 是 | — | 赢率 0–100 |
| `lost_reason` | varchar(20) | 是 | — | 输单原因，见 4.6 |
| `closed_at` | timestamptz | 是 | — | 赢单/输单关闭时间 |
| `merged_into_id` | uuid | 是 | — | 自引用：重复商机被合并到的主商机 |

金额以「分」存 `bigint` 整数，不使用浮点；`bigint` 上限远超 int32，
单笔首年金额超过 21.47 亿分（约 2147 万元）也能存。

### 4.3 阶段 `stage`

| 值 | 中文 | 含义 |
| --- | --- | --- |
| `discovery` | 初步接洽 | 默认阶段；线索转商机后的第一次接触 |
| `site_visit` | 实地带看 | 已安排/完成场地参观 |
| `proposal` | 方案报价 | 已给出会籍方案与首年报价 |
| `negotiation` | 商务谈判 | 价格、工位、入驻时间在谈 |
| `won` | 赢单 | 签约；写 `closed_at` |
| `lost` | 输单 | 关闭；必须写 `lost_reason`、`closed_at` |

约定（应用层职责，DDL 只保证默认值与值域）：

- 新建商机不传 `stage` 时落 `discovery`，`stage_changed_at` 同时落当前时间。
- 每次改 `stage` 都要把 `stage_changed_at` 更新为同一时刻，用于算阶段停留时长与漏斗转化。
- 进入 `won` / `lost` 时写 `closed_at`；`won` 建议把 `win_probability` 置 100。
- `lost` 必须带 `lost_reason`，由 CHECK 兜底，避免「输单但不知道为什么」。
- `merged_into_id` 指向保留的主商机；被合并的从商机不要物理删除，保留行以便追溯。

### 4.4 会籍档位 `membership_tier`

复用 `crm/enums.py` 的 `MembershipTier`：`flex` / `standard` / `premium` / `strategic`，可空（尚未确定时不填）。

### 4.5 空间需求 `space_type` / `seats_needed` / `area_sqm`

| 值 | 中文 |
| --- | --- |
| `hot_desk` | 流动工位 |
| `fixed_desk` | 固定工位 |
| `private_office` | 独立办公室 |
| `suite` | 套间或整层 |

`seats_needed` 与 `area_sqm` 可只填一个（例如整层按面积谈），两者都填时由业务侧校验一致性。

### 4.6 输单原因 `lost_reason`

`price` 价格 / `location` 位置 / `space` 空间不符 / `competitor` 选择竞品 / `timing` 时间不合适 / `other`。

## 5. 约束与索引

### 5.1 CHECK（9 条，名字固定，模型与迁移逐字一致）

| 约束名 | 规则 |
| --- | --- |
| `ck_crm_opportunity_stage_enum` | `stage IN ('discovery','site_visit','proposal','negotiation','won','lost')` |
| `ck_crm_opportunity_membership_tier_enum` | `membership_tier` 为空或属于四档 |
| `ck_crm_opportunity_space_type_enum` | `space_type` 为空或属于四类 |
| `ck_crm_opportunity_lost_reason_enum` | `lost_reason` 为空或属于六因 |
| `ck_crm_opportunity_stage_lost_requires_reason` | `stage <> 'lost' OR lost_reason IS NOT NULL` |
| `ck_crm_opportunity_win_probability_range` | `win_probability` 为空或在 0–100 |
| `ck_crm_opportunity_amount_non_negative` | `expected_first_year_amount_fen` 为空或 `>=0` |
| `ck_crm_opportunity_seats_non_negative` | `seats_needed` 为空或 `>=0` |
| `ck_crm_opportunity_area_non_negative` | `area_sqm` 为空或 `>=0` |

枚举列是 `varchar(20)` + CHECK，不建 PostgreSQL 命名类型：加阶段是数据迁移，不需要 `ALTER TYPE` 重写。

### 5.2 外键（5 条）

| 约束名 | 从 | 到 | 删除行为 |
| --- | --- | --- | --- |
| `fk_crm_opportunity_company_id_crm_company` | `crm_opportunity.company_id` | `crm_company.id` | 默认（RESTRICT） |
| `fk_crm_opportunity_lead_id_crm_lead` | `crm_opportunity.lead_id` | `crm_lead.id` | 默认（RESTRICT） |
| `fk_crm_opportunity_merged_into_id_crm_opportunity` | `crm_opportunity.merged_into_id` | `crm_opportunity.id` | 默认（RESTRICT） |
| `fk_crm_interaction_opportunity_id_crm_opportunity` | `crm_interaction.opportunity_id` | `crm_opportunity.id` | SET NULL |
| `fk_crm_lead_converted_opportunity_id_crm_opportunity` | `crm_lead.converted_opportunity_id` | `crm_opportunity.id` | SET NULL |

后两条是本迁移补建的反向指针：删商机不能连带删互动记录或线索，所以用 SET NULL。
`crm_lead.converted_opportunity_id` 在模型里用 `use_alter=True` 打断与 `crm_opportunity.lead_id` 的循环依赖。

### 5.3 索引（3 条）

| 索引 | 列 | 服务的查询 |
| --- | --- | --- |
| `ix_crm_opportunity_org_stage_close` | `(org_id, stage, expected_close_date)` | 按阶段看预计成交窗口、阶段漏斗 |
| `ix_crm_opportunity_org_owner_stage` | `(org_id, owner_user_id, stage)` | 招商员工作台的「我的商机按阶段」 |
| `ix_crm_opportunity_org_company` | `(org_id, company_id)` | 企业详情页的商机列表、同企业去重 |

三条索引都以 `org_id` 打头，租户条件永远在最左，避免跨租户扫描。

## 6. 迁移

```bash
export PG16_URL='postgresql+psycopg://***@***:5433/***'
export PG16_SCHEMA=crm_demo   # 可选；不给则用连接默认 schema
alembic upgrade head          # 0001 桩表 -> 0002 crm_opportunity 与两条外键
alembic current               # 0002 (head)
alembic check                 # No new upgrade operations detected.
alembic downgrade 0001        # 移除商机表与两条外键，保留 0001 桩表
alembic downgrade base        # 清空
```

`0001_baseline_crm_stubs.py` 只建本工单外键要用到的三张桩表（`crm_company` / `crm_lead` / `crm_interaction`），
由其他 CRM 工单替换为完整定义；`0002_crm_opportunity.py` 建商机表、9 条 CHECK、3 条索引，
并 `add_column` + `create_foreign_key` 补两条反向指针；降级顺序相反，先删外键列再删表。

## 7. 测试

两种运行方式：

### 7.1 离线契约测试（不设 `PG16_URL`，不连数据库）

```bash
python -m pytest -q -p no:randomly   # 不设置 PG16_URL；实测 11 passed, 26 skipped in 0.06s
```

`tests/test_offline_contract.py` 含 11 个离线用例，几秒内结束，不是数据库行为的替代品，而是让 ORM 元数据、
迁移 SQL 与 `pin_search_path` 契约在无 PostgreSQL 的环境下也能被独立复验：

- ORM 元数据（5 例）：`expected_first_year_amount_fen` 为 `BigInteger`；`crm_opportunity` 的 9 条 CHECK 名称与
  `sqltext` 齐全（含 `stage <> 'lost' OR lost_reason IS NOT NULL`、金额 `>= 0` 等）；编译出的 PostgreSQL DDL
  含 `BIGINT`、CHECK 名、两条补建外键的名称/引用 `crm_opportunity.id`/`ON DELETE SET NULL`。
- 迁移离线 SQL（3 例）：`MigrationContext.configure(dialect_name='postgresql', opts={'as_sql': True,
  'literal_binds': True, 'output_buffer': StringIO()})` + `Operations` 离线执行 `0001`、`0002` 的 `upgrade()`，
  断言建表、两条补建外键 `ADD CONSTRAINT ... FOREIGN KEY ... REFERENCES crm_opportunity ... ON DELETE SET NULL`、
  CHECK 名与三条索引；再执行 `0002` 的 `downgrade()`，断言两条外键 `DROP CONSTRAINT`、两条反向指针列
  `DROP COLUMN`、三条索引 `DROP INDEX` 与 `DROP TABLE crm_opportunity`（金额列随表移除，实现里没有单列
  `DROP COLUMN expected_first_year_amount_fen`，测试按真实迁移断言）；`ScriptDirectory` 唯一 head 为 `0002`，
  版本链 `0002 -> 0001`。
- 引擎/夹具契约（3 例）：mock 连接验证 `pin_search_path` 先执行 `SET LOCAL search_path TO "<schema>"` 再执行
  `SELECT current_schema()`，匹配时返回 schema，不匹配或返回 None 时抛带期望值/实际值的 `RuntimeError`；
  源码、AST 与 monkeypatch 验证 `make_engine` 不传 `connect_args`/`options` 且把 PIN 函数注册到
  `begin` 事件。

未设置 `PG16_URL` 时，26 个 live 用例由自身 `skipif` 跳过并给出原因；离线证据见 `evidence/08-offline-tests.log`。

### 7.2 live PG16 测试（需设置 `PG16_URL`）

```bash
export PG16_URL='postgresql+psycopg://***@***:5433/***'
python -m pytest -q -p no:randomly   # 实测 37 passed in 98.29s (0:01:38)
```

以上是独立实跑；`python scripts/collect_evidence.py` 内部以 `python -m pytest -v` 重新运行时，日志
`evidence/07-pytest.log` 记录为 `37 passed in 100.03s (0:01:40)`（26 个 live + 11 个离线；耗时随环境波动）。
每个 live 用例自建独立 schema 并跑真实 Alembic 升级，不 mock 数据库：`MigrationHarness` 使用
`crm.db.make_engine(url, schema)`，每个事务显式 `SET LOCAL search_path` 并校验 `current_schema()`，
fixture 先 `verify_schema()`，不符立即报错；结束后 `DROP SCHEMA ... CASCADE`。

| 验收标准 | 用例文件 | 用例数 | 断言要点 |
| --- | --- | --- | --- |
| AC1 升级/降级往返 + `alembic check` 零漂移 | `tests/test_ac1_migration_roundtrip.py` | 6 | 建表、列类型、降级删表、两轮往返、check 无 diff |
| AC2 `lost` 且原因为空被 CHECK 拒绝 | `tests/test_ac2_lost_reason_check.py` | 6 | 拒绝 lost+空原因；接受 lost+原因；非法阶段/原因/赢率被拒 |
| AC3 金额列 bigint 且负数被拒 | `tests/test_ac3_amount_bigint.py` | 5 | 列类型 bigint；-1 被拒；0 与 2^31 可写；负工位/负面积被拒 |
| AC4 两条补建外键 upgrade 后有、downgrade 后无 | `tests/test_ac4_foreign_keys.py` | 4 | 外键存在、写入不存在 ID 被拒、合法指针可写、降级后消失 |
| 索引存在且被命中 | `tests/test_indexes.py` | 5 | 索引列顺序；三条查询走对应索引；无索引列做反证 |
| 离线契约（ORM 元数据 / 迁移 SQL / pin 与引擎） | `tests/test_offline_contract.py` | 11 | 不设 `PG16_URL` 也运行；不连库，详见 §7.1 |

## 8. 索引命中实测（EXPLAIN）

`python scripts/explain_demo.py` 在隔离 schema 造 40 个租户、20000 行虚拟商机，`ANALYZE` 后逐条 `EXPLAIN (ANALYZE, BUFFERS)`。
完整输出见 `evidence/06-explain.log`，关键行：

```text
Q1 stage + expected_close_date 区间
  ->  Bitmap Index Scan on ix_crm_opportunity_org_stage_close
        Index Cond: ((org_id = '...') AND ((stage)::text = 'proposal') AND (expected_close_date >= '2026-02-18') AND (expected_close_date <= '2026-06-18'))
        rows=167  Execution Time: 0.243 ms

Q2 owner + stage
  ->  Bitmap Index Scan on ix_crm_opportunity_org_owner_stage
        rows=33   Execution Time: 0.085 ms

Q3 company
  ->  Bitmap Index Scan on ix_crm_opportunity_org_company
        rows=500  Execution Time: 0.650 ms

Q4 反证：name + lost_reason（无可用索引，强制关 seqscan 仍全表扫）
  Seq Scan on crm_opportunity
        Rows Removed by Filter: 19999   Execution Time: 4.118 ms
```

规划器默认就选中索引；Q1 在 `enable_seqscan=off` 下同为 Bitmap Index Scan（0.245 ms），
说明不是靠参数逼出来的。Q4 用同一张表、同样 2 万行做反向对照：没有匹配索引时只能全表扫，
因此 Q1–Q3 的索引扫描不是数据量太小导致的假象。

## 9. 对接点与已知边界

- `crm_company` / `crm_lead` / `crm_interaction` 在本工单里是桩表，只保留被引用的列；完整字段与 API 由对应 CRM 工单提供，升级时替换 0001 即可。
- `owner_user_id` 有意不建外键：用户/组织目录属其他工单，避免本迁移依赖尚未落地的表。
- 本工单不含 HTTP 接口、权限校验与软删除过滤，仅提供表结构、迁移与约束。
- `merged_into_id` 只保证指向本表，不阻止自指或环；合并逻辑在应用层校验。
- 迁移在共享库上运行时请始终设置 `PG16_SCHEMA`，避免在 `public` 下与并行工单互相干扰。

## 10. 证据

`evidence/` 下 8 份日志由 `python scripts/collect_evidence.py` 一次生成（08 在子进程中移除 `PG16_URL` 后运行），DSN 统一打码为
`postgresql+psycopg://***@***:5433/***`，不含主机、口令与本机路径：

| 文件 | 内容 |
| --- | --- |
| `01-environment.log` | Python/包版本、PostgreSQL 16.16、pgvector 0.8.7 |
| `02-alembic-upgrade.log` | 0001 -> 0002 升级输出 |
| `03-alembic-check.log` | `alembic current` 与 `alembic check` 零漂移 |
| `04-alembic-downgrade-upgrade.log` | 降级到 0001/base 再升回 head |
| `05-schema-inspect.log` | 24 列类型、9 条 CHECK、5 条外键、3 条索引 |
| `06-explain.log` | 20000 行下的 EXPLAIN 与索引命中 |
| `07-pytest.log` | 37 passed 明细（26 个 live + 11 个离线） |
| `08-offline-tests.log` | 不设 `PG16_URL` 的离线契约测试：11 passed, 26 skipped（live 用例按 skipif 跳过） |
