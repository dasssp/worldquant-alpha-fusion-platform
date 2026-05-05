# Alpha Fusion Platform

知识驱动的 Alpha 信号研究平台，对接 WorldQuant BRAIN，从前端配置参数到后端生成/校验/回测/筛选/晋级/修复/提交全链路闭环。

## 快速启动

```bash
# 终端 1 — 后端
cd /Users/zghangyu/Desktop/zy/alpha-fusion-platform
source .venv/bin/activate
uvicorn backend.api.main:app --reload --port 8001

# 终端 2 — 前端
cd /Users/zghangyu/Desktop/zy/alpha-fusion-platform/frontend
npm run dev
```

打开 `http://127.0.0.1:3000`，前端默认连接 `127.0.0.1:8001`。侧边栏可切换 API 地址。

## 界面结构（8 个 Tab）

| Tab | 功能 |
|---|---|
| **仪表盘** | 全库统计快照：指标卡、状态分布、最近批次、拒绝/修复原因、最新回测结果 |
| **生成** | 模板生成 + 数据集生成（API实时/本地注册表），字段按类型分组勾选，生成表达式列表 |
| **轮次** | Stage1 预筛选/剪枝/回测 → Round 2/3/4 筛选预览 → 策略多选晋级 → 入队/回测 |
| **结果** | 阈值推进 + 回测结果筛选（轮次/批次/dry_run）+ 平均指标 |
| **修复** | 构建修复队列 + 一键修复并排队（自动按诊断原因调整参数→生成变体→入队） |
| **提交** | 提交检查 + 优先榜（8指标综合排名） |
| **监控** | 队列管理（优先级/置顶/继续回测）+ 自动刷新 + 任务/错误流 |
| **系统** | BRAIN 登录/登出 + 报告生成/历史 + 模板目录 + 导入/同步 + 重启后端 |

## 核心工作流

```
生成 → 轮次（Stage1预筛→剪枝→回测→Round2/3/4筛选→晋级→入队→回测）
     → 结果（阈值推进）→ 修复（构建+一键修复）→ 提交（检查+优先榜）
```

## 主要功能特性

### 生成
- **模板模式**：从 config/templates.json 加载结构化 Alpha 模板，模板生成和数据集生成走同一套流水线
- **数据集模式**：本地注册表或 BRAIN API 实时拉取，字段按类型分组展示（MATRIX/VECTOR/ARRAY/STRING），默认全选可单独调整
- **原生工厂 / 模板套用**：两种生成方式，完整 settings 参数面板（市场/股票池/延迟/Decay/中性化/Truncation/算子/窗口）

### 轮次引擎
- **Stage1**：预筛选（算子+窗口过滤，含淘汰原因分析）→ 剪枝（每字段保留N个）→ 回测
- **Round 2 二阶分组**：4 种策略（全量/核心/市值焦点/波动焦点），group_neutralize/group_rank/group_zscore × 多分组维度
- **Round 3 三阶择时**：3 种策略（核心/扩展/反转），trade_when 入场出场事件组合
- **Round 4 四阶微调**：4 种策略（基础/严格/成长/防守），wrappers/neutralizations/decay/truncation 调整
- **多策略同时执行**：勾选多个策略，后端合并所有变体（去重），每个候选生成多策略的所有表达式
- **反向筛选**：Sharpe ≤ -阈值 且 Fitness ≤ -阈值 也通过，表达式自动取反
- **日期时间筛选**：datetime-local 输入，精确到分钟

### 队列管理
- **优先级排序**：queue_priority 字段，序号越小越先跑
- **一健置顶**：多选候选 → 置顶，priority 设为当前最小值-1
- **继续回测**：后端重启后可选中中断的候选重新发起
- **自动入队**：一键修复生成的候选自动进入队列

### 修复引擎
- **自动诊断**：按换手率/夏普/适应度分类 6 种原因
- **一键修复**：按诊断原因自动调整参数（decay/窗口/truncation/group_rank），生成参数变体 → 入库 → 自动入队

### 提交 & 优先榜
- **提交检查**：BRAIN 自相关/生产相关性检查
- **优先榜**：综合得分 = 1.8×Sharpe + 1.2×Fitness + 25×Margin - 相关性惩罚 - 换手惩罚（工厂模型公式），展示全部 8 个指标

### 数据展示
- **DataTable 组件**：列头排序 ▲▼、全局搜索、单列搜索 🔍（行内展开输入框）、多选勾选+全选
- **全中文化**：所有状态/原因/动作统一中文标签，文案说明无英文状态名
- **操作结果摘要**（OpResult）：8 种操作类型自动识别，结构化中文摘要面板
- **数字输入框**：NumInput 组件修复 type=number 0 删不掉的 Bug

### 安全
- BRAIN 密码仅存进程内存，不落库不记日志
- dry_run 模拟模式（本地随机指标），默认关闭
- 回测结果 dry_run 标记，默认只展示真实 BRAIN 数据
- 真实模式回测前前端拦截检查 BRAIN 登录状态

## API 端点清单

### 仪表盘
- `GET /dashboard/overview`
- `GET /dashboard/stage1`
- `GET /dashboard/jobs`
- `GET /dashboard/recent-errors`

### 认证
- `GET /auth/brain/status`
- `POST /auth/brain/login`
- `POST /auth/brain/logout`

### 生成
- `GET /templates` `GET /datasets`
- `GET /generation/brain/datasets` `GET /generation/brain/datafields`
- `POST /generation/templates/{id}/candidates`
- `POST /generation/datasets/{id}/candidates`
- `POST /generation/datasets/{id}/api-candidates`
- `POST /generation/datasets/{id}/api-template-candidates`

### 轮次
- `POST /rounds/stage1/prefilter` `POST /rounds/stage1/prune` `POST /rounds/stage1/backtest`
- `POST /rounds/queue/generated` `POST /rounds/queue/selected` `POST /rounds/backtest`
- `POST /rounds/{n}/filter/preview` `POST /rounds/{n}/filter/legacy`
- `POST /rounds/{n}/promote` `POST /rounds/{n}/queue` `POST /rounds/{n}/backtest`
- `GET /rounds/{n}/strategy-profiles` `GET /rounds/logs`

### 结果
- `GET /results/recent` `GET /candidates` `POST /results/thresholds`

### 修复
- `GET /repair/queue` `POST /repair/build` `POST /repair/auto-fix`

### 提交
- `POST /submission/checks/run` `GET /submission/checks` `GET /submission/ranking`

### 队列
- `GET /queue` `POST /queue/bump`

### 系统
- `POST /reports/generate` `GET /reports/list`
- `POST /system/import-templates` `POST /system/sync-registry` `POST /system/restart`

## 项目布局

- `frontend/` — React / Next.js 15 前端（8 Tab 单页应用）
- `backend/` — FastAPI 后端 + SQLite
  - `api/` — 路由层（9 个路由模块）
  - `services/` — 业务服务层（Generation/Backtest/Round/Submission/Report/RepairEngine）
  - `repositories/` — 数据访问层
  - `domain/` — 状态常量 + 数据模型
- `config/` — 模板定义 + 数据集注册表 + 策略配置文件
- `data/` — SQLite 数据库
- `docs/` — 架构文档 + 功能审计 + 策略模块方案
- `tests/` — 冒烟测试 + API 测试
