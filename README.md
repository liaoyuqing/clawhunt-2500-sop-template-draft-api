# 会员空间平台 · SOP 模板草稿与步骤编辑接口

面向会员空间平台的 SOP（标准作业程序）模板编辑后端：运营主管、知识管理员与模板负责岗位在线维护**草稿**，
调整阶段步骤、依赖关系与到期规则；已发布版本只读，任何修改请求都以 `409` 拒绝；需要改版时基于已发布版本
复制出新草稿再编辑。仓库内含可运行服务、请求/响应 schema、OpenAPI 文档、Alembic 迁移和 213 条 pytest 用例（默认 SQLite 内存库：209 passed + 4 条 PostgreSQL 专有用例 skip；PostgreSQL 16 上 213 passed）。

> 仓库内全部数据为虚构演示数据（org/site/岗位/账号均由 `app/seed.py` 生成），不包含任何真实客户信息。

## 技术栈

| 组件 | 版本 |
| --- | --- |
| Python | 3.11.9 |
| FastAPI | 0.165.2 |
| Pydantic | 2.14.4 |
| SQLAlchemy | 2.1.10 |
| Alembic | 1.20.1 |
| PostgreSQL | 16（部署与验证；默认测试仍走 SQLite 内存库，PG16 全套见下文） |
| Redis | 6.4.0 客户端（本工单只预留连接配置，未使用） |
| pytest / httpx | 8.4.2 / 0.29.0 |

## 目录结构

```
app/
  config.py      环境变量配置（无硬编码密钥）
  db.py          Engine/Session 持有者，便于测试注入
  models.py      4 张表：sop_template、sop_step、iam_role_dictionary、iam_user_stub
  schemas.py     请求/响应模型；due_rule 与 condition 均为判别联合
  validation.py  纯函数域校验 + DFS 环检测
  service.py     业务逻辑（状态机、权限门、seq 重排、草稿复制）
  deps.py        X-Stub-User 身份解析（S2-IAM 对接点）
  routers/sop_templates.py  11 个 HTTP 端点
migrations/       Alembic 迁移（0001 建 4 表与索引）
scripts/          export_openapi.py / render_matrix.py / print_demo_users.py
docs/             openapi.json 与 evidence 证据文件
tests/            11 个测试文件，213 条用例（其中 4 条 PG 专有，SQLite 下 skip）
```

## 本地运行

```bash
python -m venv .venv && . .venv/Scripts/activate   # Windows
pip install -r requirements.txt
uvicorn app.main:app --reload --port 8000
```

默认使用 SQLite 内存库并自动建表、灌入演示数据，方便本地直接体验。部署到 PostgreSQL 16 时：

```bash
export DATABASE_URL   # 由部署环境注入（postgresql+psycopg://… 指向 PostgreSQL 16），仓库内不保存连接串
export AUTO_CREATE_SCHEMA=false
alembic upgrade head
uvicorn app.main:app --port 8000
```

所有配置只从环境变量读取（`app/config.py`），仓库内没有任何密钥、连接串或本机路径：

| 变量 | 默认值 | 说明 |
| --- | --- | --- |
| `DATABASE_URL` | `sqlite+pysqlite:///:memory:` | 部署时指向 PostgreSQL 16 |
| `REDIS_URL` | 空 | 预留，本工单未读写 Redis |
| `IAM_MODE` | `stub` | 身份来源；上线切换为真实 IAM |
| `APP_ENV` | `local` | 运行环境标记 |
| `AUTO_CREATE_SCHEMA` | `true` | 仅本地 SQLite 自动建表 |

## 在 PostgreSQL 16 上运行

测试默认在 SQLite 内存库上跑（`209 passed, 4 skipped`，4 条 PostgreSQL 专有用例按方言 skip）。要复核 PostgreSQL 16 语义时，指向一个空库，由测试自己跑迁移再跑全套：

```bash
export SOP_TEST_DATABASE_URL='postgresql+psycopg://<user>:<password>@<host>:5432/<database>'
python -m alembic upgrade head    # 先用迁移建表，不要用 create_all 代替
python -m pytest                  # 213 passed
python scripts/pg16_evidence.py   # 一次产出迁移 + 全套 + 命名证据，写 docs/evidence/pg16-pytest.log
```

- **建表只走迁移**：`uq_sop_step_template_seq_active` 是部分唯一索引（`WHERE deleted_at IS NULL`）。`tests/conftest.py::run_migrations` 明确调用 `alembic upgrade head`，并且任何路径都不调用 `Base.metadata.create_all`——用 create_all 建表在 PG 上虽然也能建出索引，但那不是「迁移在 PostgreSQL 16 上跑通」的证据。
- **每例隔离**：`TRUNCATE sop_step, sop_template, iam_user_stub, iam_role_dictionary RESTART IDENTITY CASCADE` 后再 `seed_reference_data`；SQLite 分支仍是 `drop_all + create_all`，两种方言行为一致但 PG 不动 schema。
- **为什么必须用 PG 验**：SQLite 走的是 `sqlite_where` 那条路径，`postgresql_where` 与 PG 的部分唯一索引语义完全没被执行到。只有真 PG 会暴露两件事——(1) `_write_step_order` 的两段式重排（先停到 `TEMP_BASE+i`，再写回 `1..N`）在**非延迟**唯一索引下会不会中途撞键；(2) 软删步骤把同一 `seq` 让给新活跃步骤时，索引是否按 `deleted_at IS NULL` 放行。两条都由 `tests/test_pg16_partial_index.py` 锁定，实测日志见 `docs/evidence/pg16-pytest.log`。

## 身份桩与 S2-IAM 对接点

本工单依赖「身份与岗位」工单（S2-IAM）。在它交付前，调用方通过请求头携带身份：

```
X-Stub-User: <iam_user_stub.id 的 UUID>
```

`app/deps.py::current_user` 是唯一对接点：它把请求头解析为本地 `iam_user_stub` 记录（org_id / site_id / role_code），
`app/seed.py::seed_reference_data` 灌入 7 个岗位与 10 个虚构账号。接真实 IAM 时只替换这一个函数（改为校验令牌并
查询 IAM 的用户/岗位），service 层与路由层不需要改动。岗位是否可编辑 SOP 由 `iam_role_dictionary.can_edit_sop` 决定，
该列同样由 IAM 工单维护。

演示账号（`python scripts/print_demo_users.py` 可打印完整 UUID）：

| key | 岗位 | 组织 | 会所 |
| --- | --- | --- | --- |
| `ops_supervisor` | 运营主管 | org-demo-alpha | site-demo-north |
| `knowledge_admin` | 知识管理员 | org-demo-alpha | site-demo-north |
| `event_specialist` | 会务专员 | org-demo-alpha | site-demo-north |
| `leasing_advisor` | 招商顾问 | org-demo-alpha | site-demo-north |
| `space_steward` | 空间管家 | org-demo-alpha | site-demo-north |
| `front_desk` | 前台 | org-demo-alpha | site-demo-north |
| `auditor` | 审计员 | org-demo-alpha | site-demo-north |
| `ops_supervisor@south` | 运营主管 | org-demo-alpha | site-demo-south |
| `front_desk@south` | 前台 | org-demo-alpha | site-demo-south |
| `ops_supervisor@other` | 运营主管 | org-demo-beta | site-demo-remote |

`front_desk` / `auditor` 的 `can_edit_sop=false`：两者对任何草稿的写操作都返回 `403`，即使模板 `owner_role` 就是自己。

## 接口总表（11 个端点，业务路径 6 个 + 健康探针 1 个 = 7 条 path，共 12 个 operation）

| # | 方法与路径 | 成功码 | 说明 |
| --- | --- | --- | --- |
| 1 | `POST /api/sop/templates` | 201 | 新建草稿，可同时提交步骤列表 |
| 2 | `GET /api/sop/templates` | 200 | 列表：`status` / `site_id` / `exec_role` / `owner_role` 筛选 + 分页 |
| 3 | `GET /api/sop/templates/{id}` | 200 | 详情，步骤按 seq 升序 |
| 4 | `PATCH /api/sop/templates/{id}` | 200 | 改草稿字段；传 `steps` 时整表替换 |
| 5 | `DELETE /api/sop/templates/{id}` | 204 | 软删除草稿（模板与其步骤一起标记 deleted_at） |
| 6 | `POST /api/sop/templates/{id}/steps` | 201 | 追加步骤，seq = N+1 |
| 7 | `POST /api/sop/templates/{id}/steps/{seq}` | 201 | 在指定位置插入，后续步骤顺移 |
| 8 | `PATCH /api/sop/templates/{id}/steps/{seq}` | 200 | 修改指定步骤 |
| 9 | `DELETE /api/sop/templates/{id}/steps/{seq}` | 204 | 删除步骤、重排 seq、从其他步骤 depends_on 摘除 |
| 10 | `PUT /api/sop/templates/{id}/steps/order` | 200 | 传完整 step_ids 新顺序，按序重排为 1..N |
| 11 | `POST /api/sop/templates/{id}/draft` | 201 | 基于已发布版本复制新草稿（新 step id + 依赖重映射） |
| — | `GET /healthz` | 200 | 存活探针 |

## 状态机

8 类操作 × 3 种状态 = 24 个断言单元格（`tests/test_ac1_published_immutable.py` 参数化覆盖）：

| 状态 | 7 类草稿编辑操作 | `POST /draft` 复制 |
| --- | --- | --- |
| `draft` | 允许 | 409 `TEMPLATE_SOURCE_NOT_PUBLISHED` |
| `published` | 409 `TEMPLATE_NOT_DRAFT` | 允许（生成 version+1 的新草稿） |
| `archived` | 409 | 409 |

7 类草稿编辑操作 = PATCH 模板 / DELETE 模板 / 追加步骤 / 插入步骤 / PATCH 步骤 / DELETE 步骤 / 重排步骤。

`POST /{id}/draft` 复制规则：新草稿 `version = 源 version + 1`，`source_template_id` 指向源，
`name` 追加 ` · 修订草稿`；每个步骤生成新 UUID，`depends_on` 与 `due_rule.after_step.step_id` 按映射改写；
源模板保持 published 且内容不变。

## 判定顺序（实现顺序固定，测试逐条锁定）

```
1. 401  请求头缺失 / 非 UUID / 用户不存在
2. 404  模板不存在、跨 org、跨 site、已软删   ← 不向无权者泄露「存在但不可见」
3. 403  角色门：EDIT_ANY_ROLES 或 can_edit_sop=true 且 owner_role==本人岗位
4. 409  状态门：当前不是 draft
5. 422  域校验（阶段名、seq 连续、岗位存在、due_rule/condition、depends_on 引用与环）
```

关键点：权限先于状态（前台改已发布模板 → 403，不是 409），状态先于域校验（已发布 + 非法 exec_role → 409）。
域校验内部顺序：阶段名 → seq → 岗位 → depends_on 引用 → 环检测，错误一次性聚合返回。

## 权限模型

- `EDIT_ANY_ROLES = {ops_supervisor, knowledge_admin}`：可编辑任意草稿（本组织内）。
- 其余岗位：`iam_role_dictionary.can_edit_sop=true` **且** 模板 `owner_role` 等于本人岗位才可编辑。
- `front_desk`、`auditor` 的 `can_edit_sop=false`，任何草稿（包括自己负责的）都不可编辑。
- 站点范围：`ops_supervisor` / `knowledge_admin` / `auditor` 可读本组织所有会所；其余岗位只能读写本会所；
  跨 org 一律 404。

权限矩阵由 `scripts/render_matrix.py` 直接调用 `service.ensure_can_edit` / `ensure_can_create` 生成，
结果落在 `docs/evidence/matrix.md`（7 岗位 × 3 owner = 21 格，另有 7 行创建权限、3 状态状态机、12 个 operation 清单）。

## 保存校验与错误码

路由于 `422` 返回统一结构：`{"detail", "code": "TEMPLATE_VALIDATION_FAILED", "errors": [...]}`；
`errors` 内每条带稳定 `code` 与定位字段。

| code | 触发条件 |
| --- | --- |
| `TEMPLATE_NAME_EMPTY` / `STAGE_NAME_EMPTY` | 名称/阶段为空白 |
| `OWNER_ROLE_UNKNOWN` | owner_role 不在岗位字典或已停用 |
| `TOO_MANY_STEPS` | 步骤数 > 200 |
| `SEQ_DUPLICATE` / `SEQ_NOT_CONTIGUOUS` | seq 重复 / 不是 1..N（发布前校验） |
| `STEP_ID_DUPLICATE` | 同一模板内 step id 重复 |
| `EXEC_ROLE_UNKNOWN` | exec_role 不在岗位字典或已停用（带 seq/exec_role） |
| `DUE_RULE_STEP_UNKNOWN` | `due_rule.after_step` 指向模板外步骤 |
| `CONDITION_TOO_DEEP` | condition 嵌套深度 > 5 |
| `DEPENDS_ON_SELF` / `DEPENDS_ON_UNKNOWN` | 自依赖 / 指向模板外步骤 |
| `DEPENDS_ON_CYCLE` | 成环，响应带 `cycle`、`cycle_step_ids`、`cycle_steps` |

`due_rule` 为判别联合（`extra="forbid"`）：`relative{offset_minutes 0..525600}`、
`absolute{at 必须带时区}`、`after_step{step_id, offset_minutes}`。
`condition` 为递归判别联合：`always`、`field_equals`、`field_in`（1..50 个值）、`all`/`any`（1..20 个子条件）、`not`。

## 关键实现

### 1) seq 两阶段重排

`(template_id, seq) WHERE deleted_at IS NULL` 上有唯一索引，直接两两交换会中途撞索引。重排分两步：
先把参与重排的行停到 `TEMP_BASE + i` 的临时区（100001..），flush；再写回 `1..N`，flush。
删除步骤时把被删行 `seq += 1000` 并置 `deleted_at`，让它退出部分唯一索引，然后对剩余行重排。

在 PostgreSQL 16 上实测（`docs/evidence/pg16-pytest.log`）：`test_two_phase_reorder_swaps_sequences_on_the_live_index` 把 4 步逆序后重排，`uq_sop_step_template_seq_active` 全程生效，实跑通过；`test_soft_deleted_step_releases_its_seq_for_a_new_active_step` 证明软删行保留 `seq=2` 时新活跃步骤可复用 `seq=2`（PG 只对 `deleted_at IS NULL` 的行唯一）。

### 2) DFS 三色环检测并回取环上步骤

`app/validation.py::find_cycle` 用白/灰/黑三色 DFS：遇到灰色节点说明回到当前递归栈上的节点，
从栈中截取 `stack[index:] + [neighbor]` 即环路径（首尾闭合）。响应体：

```json
{
  "detail": "template validation failed",
  "code": "TEMPLATE_VALIDATION_FAILED",
  "errors": [{"code": "DEPENDS_ON_CYCLE", "cycle": [1, 3, 2], "cycle_step_ids": ["..."], "cycle_steps": [{"id": "...", "seq": 1, "name": "受理"}]}],
  "cycle": [1, 3, 2],
  "cycle_step_ids": ["..."],
  "cycle_steps": [{"id": "...", "seq": 1, "name": "受理"}]
}
```

顶层重复这些字段是为了让前端/告警无需遍历 `errors` 即可定位；环长 2、3、自依赖均有断言。

### 3) 数据约定

4 张表均带 `id(UUID)`、`org_id`、`site_id`、`created_at`、`created_by`、`updated_at`、`deleted_at`（软删除），
本工单不涉及金额字段；JSON 列存 `due_rule`、`condition_expr`、`depends_on`，查询只按标量列过滤。

## OpenAPI 文档片段

`python scripts/export_openapi.py` 用 FastAPI 自带 `app.openapi()` 导出 `docs/openapi.json`；
契约测试 `tests/test_openapi_contract.py` 断言：6 条业务 path、11 个业务 operation、每个 operation 都声明
`401/403/404/409/422`、9 个请求/响应 schema 齐备、`due_rule`/`condition` 的判别字段与 3/6 个分支映射完整。

## 测试

```bash
python -m pytest                      # SQLite：209 passed, 4 skipped（4 条 PG 专有用例）
python -m pytest --collect-only -q    # 213 tests collected
export SOP_TEST_DATABASE_URL=...      # PostgreSQL 16：alembic upgrade head + 213 passed
python scripts/pg16_evidence.py
```

| 测试文件 | 用例数 | 覆盖 |
| --- | --- | --- |
| test_ac1_published_immutable.py | 38 | AC1：已发布版本 7 类写操作 + 复制全部 409，3×8 状态矩阵 |
| test_ac2_dependency_cycle.py | 14 | AC2：2/3 步环、自依赖、未知依赖、跨模板依赖、原子性、DAG 放行 |
| test_ac3_reorder_reseq.py | 19 | AC3：任意置换后 1..N、插入/删除/混合操作后连续、发布前 seq 缺口 |
| test_ac4_front_desk.py | 18 | AC4：前台 8 类写操作全 403、可读、401 分支、403 不落库 |
| test_permission_matrix.py | 35 | 7 岗位 × 3 owner + 7 行创建矩阵、站点范围、停用岗位 |
| test_owner_role.py | 11 | owner_role 编辑权、改派、停用、跨会所创建 |
| test_template_api.py | 28 | CRUD、列表筛选/分页/作用域、软删、审计列 |
| test_draft_copy.py | 14 | 复制版本号、新 id、依赖与 due_rule 重映射、源不变 |
| test_validation_rules.py | 23 | 空名、未知岗位、due_rule/condition 结构、深度、聚合报错 |
| test_openapi_contract.py | 9 | path/operation/错误码/schema/判别联合/落盘文档一致 |
| test_pg16_partial_index.py | 4 | PostgreSQL 专有：迁移建出的部分唯一索引、软删让位、两段式重排；SQLite 下 skip |
| **合计** | **213** | |

SQLite 分支的真实输出（`docs/evidence/pytest.log`）：4 条 PG 专有用例按方言 skip。

```
209 passed, 4 skipped in 7.52s
213 tests collected in 0.12s
```

PostgreSQL 16 分支的真实输出（`docs/evidence/pg16-pytest.log`，先 `alembic upgrade head` 再跑全套）：

```
Running upgrade  -> 0001_sop_templates, sop templates, steps, role dictionary and the IAM stub
213 passed in 155.93s (0:02:35)
```

证据文件：`docs/evidence/pytest.log`、`docs/evidence/pytest-collect.log`、`docs/evidence/pg16-pytest.log`、
`docs/evidence/matrix.md`、`docs/evidence/environment.txt`、`docs/openapi.json`。

## 已知边界与后续工单

- **发布动作不在本工单**：`service.publish_template()` 已实现 seq/岗位/环校验，但没有暴露 HTTP 端点，
  留给后续「发布与审批」工单；测试用它构造已发布母版。
- Redis 只保留配置占位，本工单没有缓存/锁需求；并发编辑的实际串行化由数据库唯一索引兜底。
- 软删除保留行以便审计；列表/详情/写操作全部过滤 `deleted_at IS NOT NULL`。
- 身份为桩实现，未实现令牌校验、登录、权限缓存；对接点已收敛到 `app/deps.py`。
- 未包含前端与导入导出；`docs/openapi.json` 可直接生成前端 SDK。

## License

MIT
