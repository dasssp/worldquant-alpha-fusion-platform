# Alpha Fusion Platform 文档规范（全项目）

更新时间：2026-05-01  
适用范围：`/Users/zghangyu/Desktop/zy/alpha-fusion-platform`  
基准规则：[`FACTORY_REPLICA_RULES.md`](/Users/zghangyu/Desktop/zy/alpha-fusion-platform/docs/FACTORY_REPLICA_RULES.md)

---

## 1. 目标与原则

本规范用于统一平台文档的结构、命名、更新和验收标准，确保：

1. 文档语义与工厂复刻流程一致（1/2/3/4阶段不可混淆）。
2. 产品、研发、运营可依据文档直接执行。
3. 任何代码变更都能追溯到对应阶段和对应文档条目。

强约束：若与 `FACTORY_REPLICA_RULES.md` 冲突，以该文件为准。

---

## 2. 文档分层与目录规范

`docs/` 下文档按以下分层维护：

1. 规则层（Rule）
   - 目的：定义不可违背的流程与约束。
   - 文件：`FACTORY_REPLICA_RULES.md`

2. 架构层（Architecture）
   - 目的：描述系统模块边界、数据流、状态机。
   - 文件：`ARCHITECTURE.md`

3. 方案层（Plan/Design）
   - 目的：描述某项改造的范围、方案、回滚点。
   - 文件示例：`REFACTOR_PLAN.md`、`TEMPLATE_DATASET_SPLIT_PLAN.md`

4. 规范层（Standard）
   - 目的：定义文档写作与维护标准。
   - 文件：`PLATFORM_DOCUMENTATION_STANDARD.md`（本文件）

5. 运行层（Runbook）
   - 目的：描述具体操作步骤与故障处理。
   - 新增建议：`RUNBOOK_MAIN_FLOW.md`、`RUNBOOK_TROUBLESHOOTING.md`

---

## 3. 命名规范

1. 统一使用大写蛇形/帕斯卡风格文件名，语义清晰：
   - `*_RULES.md`：强规则
   - `*_PLAN.md`：改造方案
   - `*_STANDARD.md`：规范
   - `RUNBOOK_*.md`：操作手册

2. 文档标题必须包含对象与范围：
   - 示例：`阶段3筛选与晋级操作手册（独立筛选模式）`

3. 所有文档首部必须包含：
   - 更新时间（YYYY-MM-DD）
   - 适用范围（目录/模块）
   - 依赖规则文件

---

## 4. 阶段语义文档标准（必须一致）

所有涉及流程的文档必须按以下语义描述，不得改写：

1. 阶段1：预筛选 -> 剪枝 -> 提交回测（生成后首轮）
2. 阶段2：拉取阶段1结果 -> 阈值筛选 -> 剪枝 -> 二阶提升 -> 回测
3. 阶段3：拉取阶段2结果 -> 更严格筛选 -> 剪枝 -> 三阶提升 -> 回测
4. 阶段4：拉取阶段3结果 -> 提交级筛选 -> 微调 -> 提交检查

每个阶段文档必须包含：

1. 输入来源（上一阶段结果或独立筛选来源）
2. 筛选条件字段（Sharpe/Fitness/Turnover/时间）
3. 输出状态（如 `round_filtered` / `round_promoted`）
4. 下一动作按钮顺序
5. 失败分支处理

---

## 5. 页面文档规范（UI/交互）

凡描述页面流程，必须采用同一结构：

1. 本阶段说明（当前策略目标）
2. 筛选条件区
3. 筛选结果区（必须说明“条件通过/淘汰”的展示逻辑）
4. 策略配置区（先筛选，再配置）
5. 执行区（入队 -> 回测）
6. 结果与状态区（计数 + 状态码解释）

必须明确区分：

1. “筛选列表展示”与“状态落库”是两件事
2. “晋级到下一阶段”与“本阶段入队回测”是两件事

---

## 6. 策略文档规范（可扩展）

策略不得只写死在代码中，必须可配置并文档化：

1. 策略注册表文件：`config/round_strategy_profiles.json`
2. 每个策略项必须说明：
   - `label`（名称）
   - `desc`（策略意图）
   - 参数字段及含义
   - 适用阶段

3. 文档必须提供“策略 -> 表达式变化”映射示例：
   - 阶段2：`group_*` 组合如何生成二阶表达式
   - 阶段3：`trade_when(open, alpha, exit)` 的 open/exit 来源
   - 阶段4：decay/neutralization/truncation 的调整规则

---

## 7. 状态码与数据字典规范

所有操作文档必须附状态字典，至少覆盖：

1. 候选状态：`generated/queued/round_done/round_filtered/round_dropped/round_promoted`
2. 阶段1专用：`stage1_ready/stage1_pruned_out`
3. 校验/提交：`check_ready/repair_needed/gold/check_failed`

每个状态需标明：

1. 产生动作（哪个按钮）
2. 消费动作（下一个按钮）
3. 常见“0结果”原因

---

## 8. 变更联动规范（文档必须同步）

代码改动涉及以下模块时，必须同步更新文档：

1. `apps/alpha_dashboard/app.py`（按钮顺序、交互语义）
2. `backend/pipeline.py`（筛选/晋级/策略转换逻辑）
3. `backend/database.py`（状态字段、查询口径）
4. `config/round_strategy_profiles.json`（策略项定义）

同步要求：

1. PR/提交说明必须列出“改了哪些文档”
2. 若流程语义变化，先更新 `FACTORY_REPLICA_RULES.md` 并获确认，再改代码

---

## 9. 运行手册模板（建议新增文档必须套用）

```markdown
# [阶段X操作手册]

更新时间：YYYY-MM-DD
适用版本：[commit/tag]

## 目标

## 前置条件
- 登录状态
- 是否 dry_run
- 数据批次要求

## 操作步骤（严格顺序）
1.
2.
3.

## 成功判定
- 关键返回字段：
- 关键状态计数：

## 常见问题
- queued=0
- inserted=0 / duplicated>0
- 条件与结果看起来不一致

## 排查SQL/页面入口
```

---

## 10. 文档验收清单（发布前自检）

每次文档更新前必须自检：

1. 是否与 `FACTORY_REPLICA_RULES.md` 一致
2. 是否明确阶段输入/输出/状态变化
3. 是否写清按钮顺序与先后依赖
4. 是否解释“0结果”场景（重复、无候选、状态不匹配）
5. 是否给出可执行的排查路径
6. 是否标注更新时间与适用范围

---

## 11. 当前项目建议补齐文档清单

建议在 `docs/` 新增：

1. `RUNBOOK_STAGE1.md`（生成->预筛->剪枝->回测）
2. `RUNBOOK_STAGE2_TO_STAGE4.md`（筛选->策略->晋级->入队->回测）
3. `STATE_DICTIONARY.md`（全状态码字典）
4. `STRATEGY_CATALOG.md`（策略注册表说明 + 示例）
5. `TROUBLESHOOTING.md`（高频异常与修复路径）

