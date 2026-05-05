# Alpha Fusion Platform — 前后端功能全面审计

> 审计日期：2026-05-04 | 对比基准：Streamlit 旧前端（apps/alpha_dashboard/app.py） vs React 新前端（frontend/）

---

## 一、已实现功能 ✅

### 后端 API（FastAPI）
所有 40+ 端点已完整实现，与 PipelineService/RoundService/GenerationService 对接完成。

### 前端核心流程

| 功能 | 状态 | 备注 |
|---|---|---|
| 总览仪表盘 | ✅ | 指标卡 + 状态分布 + 最新结果 |
| 模板生成 | ✅ | 模板选择 + 候选数 + 一键生成 |
| 数据集生成（参数面板） | ✅ | 来源/模式/字段数/算子/窗口/settings 全部可配 |
| 数据字段列表+勾选 | ✅ | API 获取字段后默认全选，可单独调整 |
| 生成表达式列表展示 | ✅ | 生成后自动加载批次表达式 |
| Stage1 预筛选 | ✅ | 算子/窗口过滤 + 淘汰原因分析 |
| Stage1 剪枝 | ✅ | 每字段保留N个 + 退化兼容 |
| Stage1 回测 | ✅ | dry_run/live 双模式 |
| Round 2-4 筛选预览 | ✅ | 可勾选表格 + pass/suggested 标记 |
| Round 2-4 晋级 | ✅ | 策略配置下拉 + 表达式变体预览 |
| Round 2-4 入队/回测 | ✅ | 勾选区入队 + 上限可调 |
| 反向筛选（include_reverse） | ✅ | 负Sharpe也通过，表达式自动取反 |
| 阈值推进 | ✅ | 来源/目标状态可配 |
| 回测结果筛选 | ✅ | 轮次+批次过滤 + dry_run排除 |
| 修复队列 | ✅ | 构建+统计 |
| 提交检查 | ✅ | 检查+优先榜 |
| 候选浏览 | ✅ | 状态+批次筛选 |
| 任务/错误流/Round Runs | ✅ | 三表展示 |
| BRAIN 登录/登出/报告 | ✅ | |
| 全操作结果摘要（OpResult） | ✅ | 8种操作类型自动识别+中文提示 |
| 所有列表状态中文化 | ✅ | statusZh/actionZh/reasonZh |
| 日期筛选时间维度 | ✅ | datetime-local 输入，支持到分钟 |
| dry_run 模拟数据排查 | ✅ | 默认排除，可勾选包含 |

---

## 二、尚未实现 ⚠️

### P1 — 影响完整工作流

| # | 功能 | 旧前端位置 | 说明 |
|---|---|---|---|
| 1 | **主流程 Tab** | ① 主流程 | 4步流程引导（生成→轮次→结果→修复），步骤计数器，当前批次追踪 |
| 2 | **模板目录 Tab** | 模板 | 模板一览表（template_id/pattern_id/category） |
| 3 | **高级：队列/回测 Tab** | 高级：队列/回测 | 入队范围radio（批次/全部）、错误摘要（rejected_reasons/repair_reasons）、独立队列/回测按钮 |
| 4 | **导入模板按钮** | 侧边栏 | 从 templates.json 导入模板到数据库 |
| 5 | **同步注册表按钮** | 侧边栏 | 从 wiki/templates/dataset_registry.json 同步 |

### P2 — 体验增强

| # | 功能 | 旧前端位置 | 说明 |
|---|---|---|---|
| 6 | **任务自动刷新** | 高级：任务 | auto-refresh toggle + 实时错误流/结果流/状态快照 |
| 7 | **报告历史列表** | 报告 | 展示已生成的 fusion_report_*.md 文件列表 |
| 8 | **拒绝原因中文映射展示** | ② 生成 | rejected_reasons 饼图/分布 |
| 9 | **修复原因中文映射** | ⑤ 修复 | reason_stats 中文展示 |
| 10 | **Stage1 状态看板** | ② 生成/③ 轮次 | 批次当前 stage1 各状态计数 |
| 11 | **Stage1 明细列表** | ② 生成/③ 轮次 | 可按状态筛选的候选明细 |

---

## 三、后端代码清理建议 🔧

| # | 问题 | 文件 | 说明 |
|---|---|---|---|
| 1 | PipelineService 内联死代码 | backend/pipeline.py | ~800行内联方法已被委托方法覆盖，建议清理或标注 `@deprecated` |
| 2 | 重复的 _parse_expression_meta | pipeline.py + round_service.py | 两处有相同逻辑，应统一引用 |

---

## 四、今日改动清单（2026-05-04）

### 后端 (backend/)
- `database.py`: backtest_results 表加 dry_run 列 + 迁移；查询方法加 exclude_dry_run
- `result_repository.py`: upsert 加 dry_run；query 加 exclude_dry_run（默认False，内部保留全部）
- `routes_results.py`: recent_results 加 include_dry_run 参数（默认False=排除模拟）
- `routes_rounds.py`: preview/legacy 路由加 include_reverse
- `schemas.py`: RoundFilterPreviewRequest 加 include_reverse；BacktestResultRow 加 dry_run
- `backtest_service.py`: upsert_backtest_result 传 dry_run
- `round_service.py`: 
  - _parse_expression_meta 窗口提取修复（括号深度匹配）
  - stage1_prefilter: win_val is None 修复 + drop_reasons 诊断
  - stage1_prune: 优先查 stage1_prefiltered
  - preview_round_filter: include_reverse + 时间维度筛选
  - filter_round_results: include_reverse + 时间维度筛选
  - _ts_compare: 新增日期时间比较方法
- `candidate_repository.py`: list_stage1_prefiltered 新方法
- `brain_api.py`: fetch_datafields 429重试 + 分页间隔
- `routes_generation.py`: GET /brain/datafields 新端点

### 前端 (frontend/)
- `components/DataTable.tsx`: 列增加 format 回调
- `lib/api.ts`: brainDatafields + results includeDryRun
- `app/page.tsx`: 
  - 全部16处 DataTable 中文化
  - 8种操作 OpResult 摘要面板
  - 生成参数面板完整开放
  - 数据字段列表+勾选
  - 生成表达式列表展示
  - 轮次筛选条件面板
  - 策略配置下拉+详情
  - 可勾选筛选结果表格
  - 回测结果筛选 + dry_run排除
  - 反向筛选 include_reverse
  - 日期时间筛选（datetime-local）
  - 策略/筛选/生成区提示文案
  - 模拟模式默认关闭
