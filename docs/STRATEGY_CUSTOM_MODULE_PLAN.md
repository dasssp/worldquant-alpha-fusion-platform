# 策略自定义模块方案

> 日期：2026-05-04 | 状态：方案确认，待实现

---

## 目标

前端增加独立策略管理模块，允许自定义策略方案，不局限于内置的 12 个 JSON 配置。

## 架构

```
策略 = 引擎类型 + 参数配置 + settings_adjustments

引擎类型 (transform_type):
  "group"      → _adjust_group()      已有
  "trade_when" → _adjust_trade_when() 已有
  "tune"       → _adjust_tune()       已有
  (future)     → _adjust_xxx()        新增引擎时加
```

## 存储

```
config/round_strategy_profiles.json  ← 内置策略 (只读, wiki可同步)
SQLite strategy_profiles             ← 自定义策略 (CRUD)
加载时 merge: 自定义覆盖同ID内置
```

### DB Schema

```sql
CREATE TABLE strategy_profiles (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    profile_id TEXT NOT NULL UNIQUE,
    stage_no INTEGER NOT NULL CHECK(stage_no IN (2,3,4)),
    transform_type TEXT NOT NULL DEFAULT '',
    label TEXT NOT NULL,
    description TEXT DEFAULT '',
    config_json TEXT NOT NULL,
    is_active INTEGER DEFAULT 1,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
```

## API

| 方法 | 路径 | 功能 |
|---|---|---|
| GET | `/strategies?stage_no=2` | 合并后的全量列表 |
| POST | `/strategies` | 新建自定义策略 |
| PUT | `/strategies/{profile_id}` | 更新自定义策略 |
| DELETE | `/strategies/{profile_id}` | 删除自定义策略 |
| GET | `/strategies/schema?stage_no=2` | 返回该阶段字段定义（供动态表单） |

## 前端

### 策略管理模块（系统 Tab）

- 按 Stage 2/3/4 Tab 切换
- 内置策略灰显只读，自定义策略可编辑/删除
- 编辑表单按 `transform_type` 动态渲染不同字段组

### 轮次 Tab 联动

策略 chips 从 `GET /strategies?stage_no={n}` 拉取，自定义和内置混排。

## 未来扩展

- 加新引擎：注册到 `TRANSFORM_ENGINES` → 加后端方法 → 加前端表单模板
- 加新 Stage：改 CHECK 约束 + 后端分支 + 前端 Tab
- 策略导入导出：JSON 序列化分享
