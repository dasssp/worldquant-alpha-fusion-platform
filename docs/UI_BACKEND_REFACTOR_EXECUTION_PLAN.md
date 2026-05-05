# UI / Backend Refactor Execution Plan

## 目标

把 `alpha-fusion-platform` 先从“大 Streamlit 页面 + 大 PipelineService”整理为边界清晰的后端服务层，再在此基础上提供稳定的 FastAPI 接口。

本方案只覆盖两步：

1. **逻辑分离**：保留 Streamlit，但 UI 不再直接承载业务逻辑和 SQL。
2. **接口分离**：增加 FastAPI API 层，为后续 React / Next.js 前端做准备。

不要在这两步里重写整个系统，也不要迁移数据库技术栈。SQLite、现有 Streamlit 面板、现有 `backend/brain_api.py` 都先保留。

## 总原则

- 不修改 `/Users/zghangyu/Desktop/zy/raw/`。
- 不修改 `/Users/zghangyu/Desktop/zy/alpha-backtest/`。
- 不修改 `/Users/zghangyu/Desktop/zy/AGENTS.md`。
- 所有改动限制在 `/Users/zghangyu/Desktop/zy/alpha-fusion-platform/`。
- 每次拆分必须保持现有 Streamlit 面板可运行。
- 优先移动代码，不优先重写逻辑。
- 每完成一个服务模块，就补对应测试。
- UI 层禁止新增直接 SQL。
- 业务状态字符串必须集中定义，不要在页面里散落硬编码。

## Step 1：逻辑分离，保留 Streamlit

### 1.1 建立后端目录边界

新增目录：

```text
backend/
  services/
    __init__.py
    generation_service.py
    round_service.py
    backtest_service.py
    submission_service.py
    report_service.py
  repositories/
    __init__.py
    candidate_repository.py
    result_repository.py
    job_repository.py
  domain/
    __init__.py
    statuses.py
    models.py
```

职责：

- `services/`：承载业务动作，例如生成候选、阶段剪枝、运行回测、筛选晋级、提交检查、报告生成。
- `repositories/`：封装 SQL 查询和写入。
- `domain/statuses.py`：集中定义候选状态、任务状态、检查状态。
- `domain/models.py`：定义轻量 dataclass 或 TypedDict，用于表达 service 输入输出。

### 1.2 拆 `PipelineService`

当前 `backend/pipeline.py` 太大。先不要删除它，采用兼容迁移：

```text
PipelineService
  -> 调用新的 service
  -> 保留原 public method 名称
  -> 让旧 Streamlit 页面短期不崩
```

拆分顺序：

1. `GenerationService`
   - `generate_candidates`
   - `generate_candidates_from_dataset`
   - `generate_candidates_from_dataset_api`
   - `generate_candidates_from_dataset_api_template`

2. `RoundService`
   - `stage1_prefilter_candidates`
   - `stage1_prune_candidates`
   - `stage1_run_backtest`
   - `filter_prune_from_round_results`
   - `preview_round_filter`
   - `promote_selected_round_candidates`

3. `BacktestService`
   - `queue_validated_candidates`
   - `run_backtest_batch`
   - live / dry run 执行策略

4. `SubmissionService`
   - `run_submission_checks`
   - check result 入库
   - gold / check_failed 状态更新

5. `ReportService`
   - `generate_report`
   - 只写 `reports/` 或项目内允许的输出目录

### 1.3 封装 UI 当前直接 SQL

把 `apps/alpha_dashboard/app.py` 中所有 `with db.connect()` 查询迁移到 repository 或 `FusionDB` 方法。

必须处理的典型查询：

- 批次总数查询
- 批次状态统计
- 阶段明细列表
- 最近结果列表
- 修复队列列表
- 提交检查列表
- 候选状态聚合
- round run 历史

完成后，`app.py` 中不应再出现：

```python
with db.connect() as conn:
```

### 1.4 集中状态定义

新增 `backend/domain/statuses.py`：

```python
GENERATED = "generated"
REJECTED = "rejected"
STAGE1_READY = "stage1_ready"
STAGE1_PRUNED_OUT = "stage1_pruned_out"
QUEUED = "queued"
ROUND_DONE = "round_done"
ROUND_FILTERED = "round_filtered"
ROUND_DROPPED = "round_dropped"
ROUND_PROMOTED = "round_promoted"
CHECK_READY = "check_ready"
REPAIR_NEEDED = "repair_needed"
GOLD = "gold"
CHECK_FAILED = "check_failed"
FAILED = "failed"
```

然后逐步替换 backend 中散落的状态字符串。UI 可以继续保留中文映射，但 key 必须来自统一状态。

### 1.5 简化 Streamlit 页面

`apps/alpha_dashboard/app.py` 暂时不必拆成多文件，但要满足：

- 页面只读取 service / repository 返回值。
- 页面不直接写 SQL。
- 页面不拼业务状态流转。
- 页面按钮只调用一个明确 service 方法。
- 热重载兼容补丁应被移除，或至少不再继续扩展。

推荐后续再拆：

```text
apps/alpha_dashboard/
  app.py
  pages/
    generate_page.py
    rounds_page.py
    results_page.py
    repair_page.py
    submission_page.py
    reports_page.py
```

但这不是 Step 1 必须完成项。

### 1.6 Step 1 验收标准

必须满足：

- `streamlit run apps/alpha_dashboard/app.py` 能启动。
- `app.py` 不再直接调用 `db.connect()`。
- `PipelineService` public method 仍兼容旧 UI。
- 至少新增以下测试：
  - schema 初始化
  - 生成候选并入库
  - 重复表达式不重复入库
  - 阶段1剪枝状态流转
  - dry-run 阶段1回测状态流转
  - 批次状态统计查询

推荐命令：

```bash
cd /Users/zghangyu/Desktop/zy/alpha-fusion-platform
python3 -m pytest
```

## Step 2：接口分离，增加 FastAPI

### 2.1 增加 API 目录

新增：

```text
backend/
  api/
    __init__.py
    main.py
    deps.py
    routes_generation.py
    routes_rounds.py
    routes_results.py
    routes_submission.py
    routes_reports.py
```

### 2.2 依赖注入

`backend/api/deps.py` 负责创建：

- `FusionDB`
- `BrainAPIClient`
- dataset registry
- 各 service 实例

不要在 route 里手动拼路径、读配置、连 DB。

### 2.3 API 路由

先做最小可用接口：

```text
GET  /health
GET  /summary
GET  /batches
GET  /batches/{batch_id}/status

POST /generation/templates/{template_id}/candidates
POST /generation/datasets/{dataset_id}/candidates

POST /rounds/stage1/prune
POST /rounds/stage1/backtest
POST /rounds/{round_no}/filter/preview
POST /rounds/{round_no}/promote

GET  /results/recent
GET  /candidates

POST /submission/checks/run
GET  /submission/checks

POST /reports/generate
```

### 2.4 请求 / 响应模型

新增 `backend/api/schemas.py`，使用 Pydantic 定义请求响应。

示例：

```python
class Stage1PruneRequest(BaseModel):
    batch_id: str = ""
    keep_per_field: int = 5
    scan_limit: int = 2000

class Stage1BacktestRequest(BaseModel):
    batch_id: str = ""
    limit: int = 300
    dry_run: bool = True
```

返回值先复用 service 的 dict，但 route 层要保证 HTTP 错误明确，例如：

- 未登录 BRAIN：`401`
- 参数非法：`422`
- 批次不存在：`404`
- 后端执行错误：`500`

### 2.5 Streamlit 可选切换

Step 2 完成后，Streamlit 可以有两种模式：

1. 默认：继续直接调用本地 service。
2. 可选：调用本地 FastAPI。

不要在 Step 2 强行把 Streamlit 改成纯 HTTP 客户端。API 先服务于未来前端和测试自动化。

### 2.6 Step 2 验收标准

必须满足：

- FastAPI 能启动：

```bash
cd /Users/zghangyu/Desktop/zy/alpha-fusion-platform
uvicorn backend.api.main:app --reload
```

- `GET /health` 返回正常。
- `GET /summary` 能返回数据库统计。
- `POST /rounds/stage1/prune` 可驱动已有业务逻辑。
- `POST /rounds/stage1/backtest` 支持 dry-run。
- Streamlit 仍能启动并使用。
- API 层不直接写 SQL，只调用 service / repository。
- 至少新增以下 API 测试：
  - health
  - summary
  - batches
  - stage1 prune dry path
  - stage1 backtest dry path

## 推荐执行顺序

1. 新建 `domain/statuses.py`。
2. 新建 repositories，先迁移 `app.py` 中直接 SQL。
3. 新建 `GenerationService`，让 `PipelineService.generate_*` 转发。
4. 新建 `RoundService`，迁移 stage1 和 round filter / promote。
5. 新建 `BacktestService`。
6. 新建 `SubmissionService`。
7. 新建 `ReportService`。
8. 清理 `app.py` 的直接 SQL 和热重载兼容补丁。
9. 补 Step 1 测试。
10. 新建 FastAPI `backend/api/`。
11. 加 API schemas 和 routes。
12. 补 Step 2 API 测试。
13. 更新 `docs/ARCHITECTURE.md`，记录新架构。

## AI 执行提示词

把下面这段作为后续 AI 编码任务的起始提示：

```text
请按照 /Users/zghangyu/Desktop/zy/alpha-fusion-platform/docs/UI_BACKEND_REFACTOR_EXECUTION_PLAN.md 执行重构。

先完成 Step 1：逻辑分离，保留 Streamlit。

约束：
- 不修改 raw/、alpha-backtest/、AGENTS.md。
- 不删除文件。
- 不改变现有数据库表语义，必要迁移必须兼容旧库。
- 不做完整前后端重写。
- 每次迁移保持 Streamlit 可启动。
- UI 层不要新增 SQL。

优先顺序：
1. 新建 domain/statuses.py。
2. 新建 repositories，迁移 app.py 中直接 SQL。
3. 拆 GenerationService 和 RoundService。
4. 让 PipelineService 保持兼容转发。
5. 补测试并运行 pytest。

完成 Step 1 后再开始 Step 2：增加 FastAPI API 层。
```

