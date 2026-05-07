from __future__ import annotations

import json
import sys
from pathlib import Path
from datetime import date

import pandas as pd
import streamlit as st

from api_client import AlphaFusionAPIClient, AlphaFusionAPIError

PROJECT_ROOT = Path(__file__).resolve().parents[2]
if str(PROJECT_ROOT) in sys.path:
    sys.path.remove(str(PROJECT_ROOT))
sys.path.insert(0, str(PROJECT_ROOT))

from backend.bootstrap import bootstrap_templates
from backend.brain_api import BrainAPIClient, BrainCredentials
from backend.database import FusionDB
from backend.domain import statuses
from backend.pipeline import PipelineService
from backend.settings import build_paths
from backend.template_engine import load_dataset_registry

STATUS_ZH = {
    statuses.GENERATED: "已生成",
    statuses.QUEUED: "已入队",
    statuses.CHECK_READY: "待提交检查",
    statuses.REPAIR_NEEDED: "待修复",
    statuses.REJECTED: "已拒绝",
    statuses.GOLD: "已通过检查",
    statuses.CHECK_FAILED: "检查未通过",
    statuses.PENDING: "待处理",
    statuses.COMPLETED: "已完成",
    statuses.RUNNING: "运行中",
    statuses.FAILED: "失败",
    statuses.ROUND_DONE: "轮次回测完成",
    statuses.ROUND_FILTERED: "轮次筛选通过",
    statuses.ROUND_DROPPED: "轮次筛选淘汰",
    statuses.ROUND_PROMOTED: "已晋级下一轮",
    statuses.STAGE1_READY: "阶段1剪枝保留",
    statuses.STAGE1_PRUNED_OUT: "阶段1剪枝淘汰",
    statuses.PASS: "通过",
    statuses.FAIL: "失败",
    statuses.UNKNOWN: "未知",
}

REASON_ZH = {
    "unit_error_log_input": "单位错误：log 输入未无量纲化",
    "vector_without_vec_operator": "向量字段未使用 vec 算子",
    "field_not_in_registry": "字段不在注册表",
    "invalid_region": "市场区域非法",
    "invalid_universe": "股票池非法",
    "invalid_delay": "延迟参数非法",
    "missing_template_id": "缺少模板 ID",
    "HIGH_TURNOVER": "高换手",
    "LOW_FITNESS": "低 Fitness",
    "LOW_SHARPE": "低 Sharpe",
    "LOW_TURNOVER": "低换手",
    "NEAR_MISS_FITNESS": "Fitness 接近阈值",
    "NEAR_MISS_SHARPE": "Sharpe 接近阈值",
    "OTHER": "其他",
}


def zh_status(value: str) -> str:
    return STATUS_ZH.get(value, value)


def zh_reason(value: str) -> str:
    return REASON_ZH.get(value, value)


st.set_page_config(
    page_title="Alpha 融合平台",
    page_icon="AF",
    layout="wide",
    initial_sidebar_state="expanded",
)

paths = build_paths()
db = FusionDB(paths.db_path)
db.init_schema()

dataset_registry = load_dataset_registry(paths.dataset_registry_path)

if "dry_run" not in st.session_state:
    st.session_state.dry_run = True
if "brain_client" not in st.session_state:
    st.session_state.brain_client = BrainAPIClient(credentials=None)
if "api_datasets_rows" not in st.session_state:
    st.session_state.api_datasets_rows = []
if "last_batch_id" not in st.session_state:
    st.session_state.last_batch_id = ""
if "read_mode" not in st.session_state:
    st.session_state.read_mode = "本地服务模式"
if st.session_state.read_mode == "FastAPI HTTP 模式":
    st.session_state.read_mode = "FastAPI 只读模式"
if "api_base_url" not in st.session_state:
    st.session_state.api_base_url = "http://127.0.0.1:8001"

pipeline = PipelineService(db=db, brain_client=st.session_state.brain_client, dataset_registry=dataset_registry)
candidate_repo = pipeline.candidate_repo
result_repo = pipeline.result_repo
job_repo = pipeline.job_repo

st.title("Alpha 融合平台")
st.caption("知识驱动的 Alpha 研究系统（新工作区，原始文件保持不变）")

with st.sidebar:
    st.subheader("系统")
    st.text(f"DB: {paths.db_path}")
    st.radio(
        "运行模式",
        options=["本地服务模式", "FastAPI 只读模式", "FastAPI 全 HTTP 模式"],
        key="read_mode",
    )
    if st.session_state.read_mode != "本地服务模式":
        st.text_input("FastAPI 地址", key="api_base_url")
        if st.session_state.read_mode == "FastAPI 全 HTTP 模式":
            st.caption("读写操作都走 FastAPI；Streamlit 只作为前端控制台。")
        else:
            st.caption("只读区走 HTTP；写操作仍走本地 service。")
    st.session_state.dry_run = st.toggle("模拟运行模式", value=st.session_state.dry_run)
    st.caption("开启：本地模拟指标；关闭：使用真实 BRAIN API 会话。")

    with st.expander("BRAIN 登录", expanded=False):
        username = st.text_input("用户名", value="", key="brain_username")
        password = st.text_input("密码", type="password", value="", key="brain_password")
        verify_ssl = st.checkbox("启用 SSL 校验", value=True, key="brain_verify_ssl")
        if st.button("连接 BRAIN 会话", width="stretch"):
            if st.session_state.read_mode == "FastAPI 全 HTTP 模式":
                try:
                    out = AlphaFusionAPIClient(base_url=st.session_state.api_base_url).brain_login(
                        username=username,
                        password=password,
                        verify_ssl=verify_ssl,
                    )
                    st.success(out.get("message", "BRAIN 登录成功"))
                except AlphaFusionAPIError as exc:
                    st.error(f"BRAIN 登录失败：{exc}")
            else:
                creds = BrainCredentials(username=username, password=password, verify_ssl=verify_ssl)
                client = BrainAPIClient(credentials=creds)
                ok = client.login()
                if ok:
                    st.session_state.brain_client = client
                    pipeline.brain_client = client
                    st.success("BRAIN 登录成功")
                else:
                    st.error("BRAIN 登录失败")

        if st.button("断开会话", width="stretch"):
            if st.session_state.read_mode == "FastAPI 全 HTTP 模式":
                try:
                    out = AlphaFusionAPIClient(base_url=st.session_state.api_base_url).brain_logout()
                    st.info(out.get("message", "会话已清除"))
                except AlphaFusionAPIError as exc:
                    st.error(f"清除会话失败：{exc}")
            else:
                st.session_state.brain_client = BrainAPIClient(credentials=None)
                pipeline.brain_client = st.session_state.brain_client
                st.info("会话已清除")

    if st.button("导入模板", width="stretch"):
        loaded = bootstrap_templates(db, paths.template_catalog_path)
        st.success(f"已导入 {len(loaded)} 个模板")
    if st.button("从 wiki 同步注册表", width="stretch"):
        src = Path("/Users/zghangyu/Desktop/zy/wiki/templates/dataset_registry.json")
        dst = paths.dataset_registry_path
        if src.exists():
            dst.write_text(src.read_text(encoding="utf-8"), encoding="utf-8")
            st.success("已从 wiki 同步注册表")
        else:
            st.error("未找到 wiki 数据集注册表")
    if st.button("刷新", width="stretch"):
        st.rerun()

use_http_read = st.session_state.read_mode != "本地服务模式"
use_http_actions = st.session_state.read_mode == "FastAPI 全 HTTP 模式"
api_client = AlphaFusionAPIClient(base_url=st.session_state.api_base_url)


def read_data(label, api_getter, local_getter):
    if not use_http_read:
        return local_getter()
    try:
        return api_getter()
    except AlphaFusionAPIError as exc:
        st.warning(f"{label} 读取 FastAPI 失败，已使用本地服务数据：{exc}")
        return local_getter()


def run_action(label, api_action, local_action):
    if not use_http_actions:
        return local_action()
    try:
        return api_action()
    except AlphaFusionAPIError as exc:
        st.error(f"{label} 调用 FastAPI 失败：{exc}")
        st.stop()


def brain_ready() -> bool:
    if not use_http_actions:
        return st.session_state.brain_client.is_ready()
    try:
        return bool(api_client.get_brain_status().get("ready"))
    except AlphaFusionAPIError:
        return False


def show_backtest_feedback(out: dict, label: str = "回测") -> None:
    """Display interactive feedback after a backtest operation."""
    processed = out.get("processed", 0)
    failed = out.get("failed", 0)
    errors = out.get("errors", [])
    total = processed + failed

    if total == 0:
        st.warning(f"{label}：没有待处理的候选因子。")
        return

    col1, col2 = st.columns(2)
    col1.metric("回测成功", processed)
    col2.metric("回测失败", failed, delta=f"-{failed}" if failed else "0", delta_color="inverse")

    if errors:
        with st.expander(f"错误详情（{len(errors)} 条）", expanded=False):
            for err in errors[:20]:
                st.text(f"候选ID {err.get('candidate_id', '?')}: {err.get('error', str(err))[:200]}")

    with st.expander("轮次运行日志（最新）", expanded=False):
        logs = [dict(r) for r in db.list_round_run_logs(limit=10)]
        if logs:
            ldf = pd.DataFrame(logs)
            ldf["时间"] = ldf["created_at"].astype(str)
            show_cols = ["run_id", "round_no", "action", "时间"]
            st.dataframe(ldf[show_cols], width="stretch", hide_index=True, height=200)
        else:
            st.info("暂无轮次日志。")


dashboard_overview = read_data(
    "Dashboard",
    api_client.get_dashboard_overview,
    lambda: {
        "summary": db.summary_counts(),
        "status_counts": db.candidate_status_counts(),
        "recent_batches": db.list_recent_batches(limit=10),
        "rejected_reasons": db.rejected_reason_counts(),
        "repair_reasons": {},
    },
)
summary = dashboard_overview["summary"]
status_counts = dashboard_overview.get("status_counts", {})
col1, col2, col3, col4, col5, col6 = st.columns(6)
col1.metric("模板", summary["templates"])
col2.metric("候选", summary["alpha_candidates"])
col3.metric("任务", summary["simulation_jobs"])
col4.metric("结果", summary["backtest_results"])
col5.metric("修复队列", summary["repair_queue"])
col6.metric("检查", summary.get("submission_checks", 0))

tab_flow, tab_generate, tab_rounds, tab_results, tab_repair, tab_submit, tab_templates, tab_queue, tab_jobs, tab_candidates, tab_reports = st.tabs(
    [
        "① 主流程",
        "② 生成",
        "③ 轮次引擎",
        "④ 结果",
        "⑤ 修复",
        "⑥ 提交检查",
        "模板",
        "高级：队列/回测",
        "高级：任务",
        "高级：候选",
        "报告",
    ]
)

with tab_flow:
    st.subheader("主流程（只走这条线）")
    st.info("建议固定顺序：1) 生成 -> 2) 轮次引擎（入队->回测->筛选->晋级）-> 3) 结果 -> 4) 修复/提交检查")
    f1, f2, f3, f4 = st.columns(4)
    f1.metric("Step1 已生成", status_counts.get(statuses.GENERATED, 0))
    f2.metric("Step2 已入队", status_counts.get(statuses.QUEUED, 0))
    f3.metric("Step3 待检查", status_counts.get(statuses.CHECK_READY, 0))
    f4.metric("Step4 待修复", status_counts.get(statuses.REPAIR_NEEDED, 0))
    st.markdown(
        """
1. **先去「生成」页签**：选择工厂模式（原生）并生成，确认 `valid_inserted > 0`。  
2. **再去「轮次引擎」页签**：严格按按钮顺序点击 `1)本轮入队 -> 2)执行本轮回测 -> 3)执行本轮筛选 -> 4)晋级下一轮`。  
3. **然后看「结果」页签**：确认 Sharpe/Fitness/Turnover。  
4. **最后处理「修复 / 提交检查」**：仅处理结果里不达标或待提交项。  
"""
    )
    if st.session_state.last_batch_id:
        st.success(f"当前批次：{st.session_state.last_batch_id}")
    else:
        st.warning("当前还没有批次。请先到“生成”页签跑一次。")

with tab_generate:
    st.subheader("生成候选")
    generation_mode = st.radio("生成模式", options=["模板模式", "数据集模式"], horizontal=True)

    if generation_mode == "模板模式":
        templates = read_data(
            "模板列表",
            api_client.get_templates,
            lambda: [dict(r) for r in db.list_templates()],
        )
        if not templates:
            st.info("请先导入模板。")
        else:
            template_ids = [r["template_id"] for r in templates]
            selected_template = st.selectbox("模板", options=template_ids)
            max_candidates = st.slider("最大候选数", min_value=20, max_value=500, value=120, step=20, key="tpl_max")

            if st.button("模板生成 + 校验 + 入库", width="stretch"):
                result = run_action(
                    "模板生成",
                    lambda: api_client.generate_template_candidates(selected_template, int(max_candidates)),
                    lambda: pipeline.generate_candidates(db.get_template_payload(selected_template), max_candidates=max_candidates),
                )
                st.session_state.last_batch_id = result.get("batch_id", "")
                st.success("生成完成")
                if "reject_reasons" in result and result["reject_reasons"]:
                    result["reject_reasons"] = {zh_reason(k): v for k, v in result["reject_reasons"].items()}
                st.json(result)
    else:
        source_mode = st.radio("数据集来源", options=["API实时（推荐）", "本地注册表（兜底）"], horizontal=True)
        dataset_ids: list[str] = []
        api_dataset_count = None
        if source_mode.startswith("API"):
            if not brain_ready():
                st.warning("API实时模式需要先完成 BRAIN 登录。")
            else:
                q1, q2, q3 = st.columns(3)
                with q1:
                    ds_region = st.selectbox("数据集查询市场", options=["USA", "CHN", "EUR", "ASI", "GLB", "JPN", "KOR", "TWN"], index=0, key="ds_query_region")
                with q2:
                    ds_universe = st.selectbox("数据集查询股票池", options=["TOP3000", "TOP2000", "TOP1000", "ALL"], index=0, key="ds_query_universe")
                with q3:
                    ds_delay = st.number_input("数据集查询延迟", min_value=0, max_value=5, value=1, key="ds_query_delay")

                if st.button("获取 API 数据集列表", width="stretch"):
                    try:
                        ds_payload = run_action(
                            "获取 API 数据集列表",
                            lambda: api_client.get_brain_datasets(
                                region=ds_region,
                                universe=ds_universe,
                                delay=int(ds_delay),
                            ),
                            lambda: st.session_state.brain_client.fetch_datasets(
                                region=ds_region,
                                universe=ds_universe,
                                delay=int(ds_delay),
                            ),
                        )
                        if isinstance(ds_payload, dict):
                            rows = ds_payload.get("results", [])
                        elif isinstance(ds_payload, list):
                            rows = ds_payload
                        else:
                            rows = []
                        norm_rows = []
                        for r in rows:
                            if isinstance(r, dict):
                                norm_rows.append(r)
                            elif isinstance(r, str) and r.strip():
                                norm_rows.append({"id": r.strip(), "name": r.strip()})
                        st.session_state.api_datasets_rows = norm_rows
                        st.success(f"已获取 {len(st.session_state.api_datasets_rows)} 个数据集")
                    except Exception as e:
                        st.error(f"获取API数据集失败：{e}")

                if st.session_state.api_datasets_rows:
                    preview = pd.DataFrame(st.session_state.api_datasets_rows)
                    show_cols = [c for c in ["id", "name", "description", "category"] if c in preview.columns]
                    if show_cols:
                        st.dataframe(preview[show_cols], width="stretch", hide_index=True, height=240)
                    else:
                        st.dataframe(preview, width="stretch", hide_index=True, height=240)
                    dataset_ids = sorted({d.get("id", "") for d in st.session_state.api_datasets_rows if d.get("id")})
                    api_dataset_count = len(dataset_ids)
        else:
            ds_map = dataset_registry.get("datasets", {})
            dataset_ids = sorted(ds_map.keys())

        if not dataset_ids:
            st.warning("当前来源下没有可用数据集。请检查登录状态或同步注册表。")
        else:
            if api_dataset_count is not None:
                st.caption(f"API已加载数据集数量：{api_dataset_count}")
            c1, c2 = st.columns(2)
            with c1:
                dataset_id = st.selectbox("数据集", options=dataset_ids)
                max_fields = st.number_input("字段采样上限", min_value=5, max_value=200, value=40, step=5)
                max_candidates = st.slider("最大候选数", min_value=20, max_value=800, value=200, step=20, key="ds_max")
            with c2:
                dataset_gen_mode = st.radio(
                    "数据集生成方式",
                    options=["原生工厂模式", "模板套用模式"],
                    horizontal=True,
                )
                windows_text = st.text_input("时间窗口（逗号分隔）", value="5,10,22,66")
                basic_ops_text = st.text_input("基础算子（逗号分隔）", value="rank,zscore,normalize,reverse,inverse")
                ts_ops_text = st.text_input("时序算子（逗号分隔）", value="ts_rank,ts_mean,ts_zscore,ts_delta,ts_std_dev")
                selected_dataset_template = None
                if dataset_gen_mode == "模板套用模式":
                    templates = read_data(
                        "模板列表",
                        api_client.get_templates,
                        lambda: [dict(r) for r in db.list_templates()],
                    )
                    if templates:
                        template_ids = [r["template_id"] for r in templates]
                        selected_dataset_template = st.selectbox("套用模板", options=template_ids, key="ds_tpl_pick")
                    else:
                        st.warning("当前没有可用模板，请先在“模板目录”导入模板。")

            c3, c4, c5 = st.columns(3)
            with c3:
                region = st.selectbox("市场", options=["USA", "CHN", "EUR", "ASI", "GLB", "JPN", "KOR", "TWN"], index=0)
            with c4:
                universe = st.selectbox("股票池", options=["TOP3000", "TOP2000", "TOP1000", "ALL"], index=0)
            with c5:
                delay = st.number_input("延迟", min_value=0, max_value=5, value=1)

            c6, c7, c8 = st.columns(3)
            with c6:
                decay = st.number_input("Decay", min_value=1, max_value=30, value=6)
            with c7:
                neutralization = st.selectbox(
                    "中性化",
                    options=["NONE", "MARKET", "SECTOR", "INDUSTRY", "SUBINDUSTRY"],
                    index=4,
                )
            with c8:
                truncation = st.number_input("Truncation", min_value=0.0, max_value=0.2, value=0.08, step=0.01, format="%.2f")

            if st.button("数据集生成 + 校验 + 入库", width="stretch"):
                try:
                    windows = [int(x.strip()) for x in windows_text.split(",") if x.strip()]
                    basic_ops = [x.strip() for x in basic_ops_text.split(",") if x.strip()]
                    ts_ops = [x.strip() for x in ts_ops_text.split(",") if x.strip()]
                    settings = {
                        "region": region,
                        "universe": universe,
                        "delay": int(delay),
                        "decay": int(decay),
                        "neutralization": neutralization,
                        "truncation": float(truncation),
                    }
                    if source_mode.startswith("API"):
                        if not hasattr(pipeline, "generate_candidates_from_dataset_api"):
                            st.error("检测到旧版运行实例，请点击侧边栏“刷新”或重启 Streamlit 后重试。")
                            st.stop()
                        if dataset_gen_mode == "模板套用模式":
                            if not selected_dataset_template:
                                st.error("请先选择一个模板。")
                                st.stop()
                            result = run_action(
                                "API 数据集模板生成",
                                lambda: api_client.generate_dataset_api_template_candidates(
                                    dataset_id=dataset_id,
                                    template_id=selected_dataset_template,
                                    max_fields=int(max_fields),
                                    max_candidates=int(max_candidates),
                                    settings=settings,
                                    max_api_records=500,
                                ),
                                lambda: pipeline.generate_candidates_from_dataset_api_template(
                                    dataset_id=dataset_id,
                                    template=db.get_template_payload(selected_dataset_template),
                                    max_fields=int(max_fields),
                                    max_candidates=int(max_candidates),
                                    settings=settings,
                                    max_api_records=500,
                                ),
                            )
                        else:
                            result = run_action(
                                "API 数据集生成",
                                lambda: api_client.generate_dataset_api_candidates(
                                    dataset_id=dataset_id,
                                    max_fields=int(max_fields),
                                    basic_ops=basic_ops,
                                    ts_ops=ts_ops,
                                    windows=windows,
                                    max_candidates=int(max_candidates),
                                    settings=settings,
                                    max_api_records=500,
                                ),
                                lambda: pipeline.generate_candidates_from_dataset_api(
                                    dataset_id=dataset_id,
                                    max_fields=int(max_fields),
                                    basic_ops=basic_ops,
                                    ts_ops=ts_ops,
                                    windows=windows,
                                    max_candidates=int(max_candidates),
                                    settings=settings,
                                    max_api_records=500,
                                ),
                            )
                    else:
                        if dataset_gen_mode == "模板套用模式":
                            st.error("模板套用模式当前只支持 API 实时数据源，请切到 API 实时。")
                            st.stop()
                        result = run_action(
                            "数据集生成",
                            lambda: api_client.generate_dataset_candidates(
                                dataset_id=dataset_id,
                                max_fields=int(max_fields),
                                basic_ops=basic_ops,
                                ts_ops=ts_ops,
                                windows=windows,
                                max_candidates=int(max_candidates),
                                settings=settings,
                            ),
                            lambda: pipeline.generate_candidates_from_dataset(
                                dataset_id=dataset_id,
                                max_fields=int(max_fields),
                                basic_ops=basic_ops,
                                ts_ops=ts_ops,
                                windows=windows,
                                max_candidates=int(max_candidates),
                                settings=settings,
                            ),
                        )
                    st.session_state.last_batch_id = result.get("batch_id", "")
                    st.success("生成完成")
                    if "reject_reasons" in result and result["reject_reasons"]:
                        result["reject_reasons"] = {zh_reason(k): v for k, v in result["reject_reasons"].items()}
                    st.json(result)
                    if st.session_state.last_batch_id:
                        st.info(f"本次批次ID：{st.session_state.last_batch_id}")
                except Exception as e:
                    st.error(f"数据集模式生成失败：{e}")

    st.divider()
    st.subheader("阶段1：剪枝 + 回测（工厂复刻）")
    st.caption("阶段1入口放在生成页：对本次批次做剪枝后提交回测。后续按阶段2/3/4继续。")
    recent_batches = read_data(
        "批次列表",
        lambda: api_client.get_batches(limit=30),
        lambda: db.list_recent_batches(limit=30),
    )
    if st.session_state.last_batch_id and st.session_state.last_batch_id not in recent_batches:
        recent_batches = [st.session_state.last_batch_id] + recent_batches
    default_batch = st.session_state.last_batch_id if st.session_state.last_batch_id else (recent_batches[0] if recent_batches else "")
    stage1_batch = st.selectbox(
        "阶段1批次",
        options=recent_batches if recent_batches else [""],
        index=(recent_batches.index(default_batch) if default_batch in recent_batches else 0) if recent_batches else 0,
        key="gen_stage1_batch",
    )
    batch_total = candidate_repo.count_by_batch(stage1_batch)
    if batch_total == 0:
        st.warning("该批次当前无入库记录（可能本次生成全重复/未插入）。")
    else:
        st.caption(f"该批次当前记录数：{batch_total}")
    s1, s2 = st.columns(2)
    with s1:
        keep_per_field = st.number_input("阶段1每字段保留数", min_value=1, max_value=100, value=5, step=1, key="gen_stage1_keep_per_field")
    with s2:
        run_limit = st.number_input("阶段1回测上限", min_value=10, max_value=1000, value=300, step=10, key="gen_stage1_run_limit")
    b1, b2 = st.columns(2)
    with b1:
        if st.button("1.1 剪枝", width="stretch", key="gen_btn_stage1_prune"):
            out = run_action(
                "阶段1剪枝",
                lambda: api_client.stage1_prune(stage1_batch, int(keep_per_field), 5000),
                lambda: pipeline.stage1_prune_candidates(
                    batch_id=stage1_batch,
                    keep_per_field=int(keep_per_field),
                    scan_limit=5000,
                ),
            )
            st.json(out)
    with b2:
        if st.button("1.2 提交回测", width="stretch", key="gen_btn_stage1_backtest"):
            if not st.session_state.dry_run and not brain_ready():
                st.error("真实模式需要先完成 BRAIN 登录。")
            else:
                with st.spinner("正在提交阶段1回测并等待 BRAIN 模拟结果..."):
                    out = run_action(
                        "阶段1回测",
                        lambda: api_client.stage1_backtest(stage1_batch, int(run_limit), bool(st.session_state.dry_run)),
                        lambda: pipeline.stage1_run_backtest(
                            batch_id=stage1_batch,
                            limit=int(run_limit),
                            dry_run=st.session_state.dry_run,
                        ),
                    )
                show_backtest_feedback(out, label="阶段1回测")

    st.markdown("**阶段1状态看板（当前批次）**")
    sdict = candidate_repo.status_counts_for_batch_round(stage1_batch, round_no=1)
    k1, k2, k3, k4 = st.columns(4)
    k1.metric("已生成", sdict.get(statuses.GENERATED, 0))
    k2.metric("剪枝保留", sdict.get(statuses.STAGE1_READY, 0))
    k3.metric("剪枝淘汰", sdict.get(statuses.STAGE1_PRUNED_OUT, 0))
    k4.metric("回测完成", sdict.get(statuses.ROUND_DONE, 0))

    with st.expander("阶段1明细列表（可直观看筛选/剪枝结果）", expanded=True):
        stage1_status_labels = {
            "ALL": "全部",
            statuses.GENERATED: "已生成",
            statuses.STAGE1_READY: "剪枝保留",
            statuses.STAGE1_PRUNED_OUT: "剪枝淘汰",
            statuses.QUEUED: "已入队",
            statuses.ROUND_DONE: "回测完成",
            statuses.FAILED: "失败",
        }
        default_stage1_status_key = statuses.STAGE1_READY if sdict.get(statuses.STAGE1_READY, 0) > 0 else "ALL"
        selected_stage1_label = st.selectbox(
            "查看状态",
            options=list(stage1_status_labels.values()),
            index=list(stage1_status_labels.keys()).index(default_stage1_status_key),
            key="gen_stage1_status_filter",
        )
        rev = {v: k for k, v in stage1_status_labels.items()}
        selected_stage1_status = rev[selected_stage1_label]
        drows = candidate_repo.list_batch_candidates(
            batch_id=stage1_batch,
            status=selected_stage1_status,
            limit=500,
        )
        if drows:
            st.caption(f"当前列表记录：{len(drows)}")
            ddf = pd.DataFrame([dict(r) for r in drows])
            ddf["状态"] = ddf["status"].map(zh_status)
            if "reject_reason" in ddf.columns:
                ddf["原因"] = ddf["reject_reason"].map(zh_reason)
            ddf.rename(
                columns={
                    "candidate_id": "候选ID",
                    "expression": "表达式",
                    "template_id": "模板ID",
                    "pattern_id": "模式ID",
                    "source_mode": "来源模式",
                    "status": "状态码",
                    "reject_reason": "原因码",
                    "created_at": "创建时间",
                },
                inplace=True,
            )
            show_cols = [c for c in ["候选ID", "状态", "状态码", "来源模式", "模板ID", "模式ID", "表达式", "原因", "原因码", "创建时间"] if c in ddf.columns]
            st.dataframe(ddf[show_cols], width="stretch", hide_index=True, height=280)
        else:
            st.info("该状态下暂无记录。")

with tab_queue:
    st.caption("高级调试区：主流程请优先使用“轮次引擎”，这里只用于补跑/排障。")
    st.subheader("队列与回测")
    monitor = read_data(
        "队列监控",
        api_client.get_dashboard_overview,
        lambda: pipeline.monitor_snapshot(),
    )
    m1, m2, m3, m4 = st.columns(4)
    m1.metric("已生成", monitor["status_counts"].get(statuses.GENERATED, 0))
    m2.metric("已入队", monitor["status_counts"].get(statuses.QUEUED, 0))
    m3.metric("待检查", monitor["status_counts"].get(statuses.CHECK_READY, 0))
    m4.metric("待修复", monitor["status_counts"].get(statuses.REPAIR_NEEDED, 0))

    with st.expander("实时错误摘要", expanded=False):
        rej = monitor.get("rejected_reasons", {})
        rep = monitor.get("repair_reasons", {})
        if rej:
            st.write("拒绝原因分布")
            st.json({zh_reason(k): v for k, v in rej.items()})
        if rep:
            st.write("修复原因分布")
            st.json({zh_reason(k): v for k, v in rep.items()})
        if not rej and not rep:
            st.info("暂无错误摘要。")

    col_q1, col_q2 = st.columns(2)
    with col_q1:
        queue_scope = st.radio("入队范围", options=["仅当前批次（推荐）", "全部已生成"], horizontal=True)
        recent_batches = read_data(
            "批次列表",
            lambda: api_client.get_batches(limit=30),
            lambda: db.list_recent_batches(limit=30),
        )
        default_batch = st.session_state.last_batch_id if st.session_state.last_batch_id else (recent_batches[0] if recent_batches else "")
        selected_batch = st.selectbox("选择批次", options=recent_batches, index=recent_batches.index(default_batch) if default_batch in recent_batches else 0) if recent_batches else ""
        queue_limit = st.number_input("入队数量", min_value=10, max_value=500, value=80, step=10)
        if st.button("将已生成候选加入队列", width="stretch"):
            if queue_scope.startswith("仅当前批次"):
                if not selected_batch:
                    st.error("没有可用批次，请先生成候选。")
                    st.stop()
                out = run_action(
                    "批次入队",
                    lambda: api_client.queue_generated(batch_id=selected_batch, limit=int(queue_limit), mode="single"),
                    lambda: pipeline.queue_validated_candidates_by_batch(batch_id=selected_batch, limit=int(queue_limit), mode="single"),
                )
            else:
                out = run_action(
                    "候选入队",
                    lambda: api_client.queue_generated(limit=int(queue_limit), mode="single"),
                    lambda: pipeline.queue_validated_candidates(limit=int(queue_limit), mode="single"),
                )
            st.json(out)
    with col_q2:
        run_limit = st.number_input("回测批次大小", min_value=10, max_value=500, value=50, step=10)
        if st.button("执行回测批次", width="stretch"):
            if not st.session_state.dry_run and not brain_ready():
                st.error("真实模式需要先完成 BRAIN 登录。")
            else:
                with st.spinner("正在执行回测批次并等待 BRAIN 模拟结果..."):
                    out = run_action(
                        "执行回测批次",
                        lambda: api_client.run_backtest_batch(limit=int(run_limit), dry_run=bool(st.session_state.dry_run)),
                        lambda: pipeline.run_backtest_batch(limit=int(run_limit), dry_run=st.session_state.dry_run),
                    )
                show_backtest_feedback(out, label="批次回测")

    st.caption("建议先用模拟模式跑通模板和校验流程，再切换真实模式。")

with tab_rounds:
    st.subheader("四轮迭代引擎（分阶段）")
    st.caption("此处仅处理 2/3/4 阶段。1阶段已移到“生成”页。")

    def render_stage(stage_no: int) -> None:
        st.markdown(f"### {stage_no}阶段")
        stage_strategy_text = {
            1: "阶段调整策略：筛选后晋级时做 group 二阶化（group_neutralize / group_rank / group_zscore）。",
            2: "阶段调整策略：原工厂二阶分组策略（group_* × 多分组维度）。",
            3: "阶段调整策略：原工厂三阶 trade_when 策略（open/exit 条件组合）。",
            4: "阶段调整策略：原工厂四阶微调策略（decay/neutralization/truncation 调整）。",
        }.get(stage_no, "阶段调整策略：默认。")
        st.caption(stage_strategy_text)
        strategy_options = {}
        if stage_no == 1:
            c1, c2 = st.columns(2)
            with c1:
                gops = st.multiselect(
                    "1阶段 Group算子",
                    options=["group_neutralize", "group_rank", "group_zscore"],
                    default=["group_neutralize", "group_rank", "group_zscore"],
                    key="stage1_group_ops",
                )
            with c2:
                gtarget = st.selectbox("1阶段 分组目标", options=["sector", "industry", "subindustry"], index=2, key="stage1_group_target")
            strategy_options = {"group_ops": gops, "group_target": gtarget}
        if stage_no == 1:
            recent_batches = read_data(
                "批次列表",
                lambda: api_client.get_batches(limit=30),
                lambda: db.list_recent_batches(limit=30),
            )
            default_batch = st.session_state.last_batch_id if st.session_state.last_batch_id else (recent_batches[0] if recent_batches else "")
            stage_batch = st.selectbox(
                f"{stage_no}阶段批次",
                options=recent_batches if recent_batches else [""],
                index=(recent_batches.index(default_batch) if default_batch in recent_batches else 0) if recent_batches else 0,
                key=f"stage{stage_no}_batch",
            )
            s1, s2, s3 = st.columns(3)
            with s1:
                prefilter_limit = st.number_input("1阶段预筛扫描上限", min_value=50, max_value=5000, value=1200, step=50, key="stage1_prefilter_limit")
            with s2:
                keep_per_field = st.number_input("1阶段每字段保留数", min_value=1, max_value=100, value=5, step=1, key="stage1_keep_per_field")
            with s3:
                run_limit = st.number_input("1阶段回测上限", min_value=10, max_value=1000, value=300, step=10, key="stage1_run_limit")

            op_default = ["rank", "zscore", "normalize", "ts_rank", "ts_mean", "ts_delta", "ts_zscore", "ts_std_dev"]
            win_default = [5, 10, 22, 66]
            c1, c2 = st.columns(2)
            with c1:
                allowed_ops = st.multiselect("1阶段允许算子（空=不过滤）", options=op_default, default=op_default, key="stage1_allowed_ops")
            with c2:
                allowed_windows = st.multiselect("1阶段允许窗口（空=不过滤）", options=win_default, default=win_default, key="stage1_allowed_windows")

            b1, b2, b3 = st.columns(3)
            with b1:
                if st.button("1.0 预筛选", width="stretch", key="btn_stage1_prefilter"):
                    out = run_action(
                        "阶段1预筛选",
                        lambda: api_client.stage1_prefilter(
                            batch_id=stage_batch,
                            scan_limit=int(prefilter_limit),
                            allowed_operators=allowed_ops,
                            allowed_windows=[int(x) for x in allowed_windows],
                        ),
                        lambda: pipeline.stage1_prefilter_candidates(
                            batch_id=stage_batch,
                            scan_limit=int(prefilter_limit),
                            allowed_operators=allowed_ops,
                            allowed_windows=[int(x) for x in allowed_windows],
                        ),
                    )
                    st.json(out)
            with b2:
                if st.button("1.1 剪枝", width="stretch", key="btn_stage1_prune"):
                    out = run_action(
                        "阶段1剪枝",
                        lambda: api_client.stage1_prune(stage_batch, int(keep_per_field), int(prefilter_limit)),
                        lambda: pipeline.stage1_prune_candidates(
                            batch_id=stage_batch,
                            keep_per_field=int(keep_per_field),
                            scan_limit=int(prefilter_limit),
                        ),
                    )
                    st.json(out)
            with b3:
                if st.button("1.2 提交回测", width="stretch", key="btn_stage1_backtest"):
                    if not st.session_state.dry_run and not brain_ready():
                        st.error("真实模式需要先完成 BRAIN 登录。")
                    else:
                        with st.spinner("正在提交阶段1回测并等待 BRAIN 模拟结果..."):
                            out = run_action(
                                "阶段1回测",
                                lambda: api_client.stage1_backtest(stage_batch, int(run_limit), bool(st.session_state.dry_run)),
                                lambda: pipeline.stage1_run_backtest(
                                    batch_id=stage_batch,
                                    limit=int(run_limit),
                                    dry_run=st.session_state.dry_run,
                                ),
                            )
                        show_backtest_feedback(out, label="阶段1回测")
        else:
            # 按页面操作习惯：先展示筛选区，再展示入队/回测执行区
            st.caption(f"操作顺序：{stage_no}.1 生成筛选列表 -> {stage_no}.2 勾选晋级 -> {stage_no}.3 入队 -> {stage_no}.4 回测")
            st.markdown("**筛选条件**")
            f1, f2, f3, f4, f5, f6, f7 = st.columns(7)
            with f1:
                sharpe_min = st.number_input(f"{stage_no}阶段 Sharpe", value=1.10, step=0.05, key=f"stage{stage_no}_sharpe")
            with f2:
                fitness_min = st.number_input(f"{stage_no}阶段 Fitness", value=0.80, step=0.05, key=f"stage{stage_no}_fitness")
            with f3:
                turnover_max = st.number_input(f"{stage_no}阶段 Turnover", value=0.75, step=0.05, key=f"stage{stage_no}_turnover")
            with f4:
                start_date = st.date_input(f"{stage_no}阶段开始", value=date.today(), key=f"stage{stage_no}_start_date")
            with f5:
                end_date = st.date_input(f"{stage_no}阶段结束", value=date.today(), key=f"stage{stage_no}_end_date")
            with f6:
                prune_top_n = st.number_input(f"{stage_no}阶段TopN", min_value=10, max_value=1000, value=120, step=10, key=f"stage{stage_no}_topn")
            with f7:
                prune_max_per_pattern = st.number_input(f"{stage_no}阶段每模式上限", min_value=1, max_value=200, value=40, step=1, key=f"stage{stage_no}_maxpp")
            independent_mode = False
            if stage_no in (3, 4):
                independent_mode = st.checkbox(
                    f"{stage_no}阶段独立筛选（不依赖上一阶段回测）",
                    value=True,
                    key=f"stage{stage_no}_independent_mode",
                )

            p1, p2 = st.columns(2)
            filter_payload = {
                "sharpe_min": float(sharpe_min),
                "fitness_min": float(fitness_min),
                "turnover_max": float(turnover_max),
                "independent_mode": independent_mode,
                "start_date": start_date.isoformat(),
                "end_date": end_date.isoformat(),
                "top_n": int(prune_top_n),
                "max_per_pattern": int(prune_max_per_pattern),
                "limit": 1500,
            }
            with p1:
                if st.button(f"{stage_no}.1 按条件生成筛选列表", width="stretch", key=f"btn_stage{stage_no}_preview"):
                    preview_rows = run_action(
                        f"{stage_no}阶段筛选预览",
                        lambda: api_client.preview_round_filter(stage_no, filter_payload),
                        lambda: pipeline.preview_round_filter(
                            round_no=stage_no,
                            sharpe_min=float(sharpe_min),
                            fitness_min=float(fitness_min),
                            turnover_max=float(turnover_max),
                            independent_mode=independent_mode,
                            start_date=start_date.isoformat(),
                            end_date=end_date.isoformat(),
                            top_n=int(prune_top_n),
                            max_per_pattern=int(prune_max_per_pattern),
                            limit=1500,
                        ),
                    )
                    st.session_state[f"stage{stage_no}_preview_rows"] = preview_rows
                    st.session_state[f"stage{stage_no}_adjustment_blocked"] = False
                    st.success(f"{stage_no}阶段筛选列表：{len(preview_rows)} 条")
            with p2:
                if st.button(f"{stage_no}.1.1 兼容旧流程预览（不写状态）", width="stretch", key=f"btn_stage{stage_no}_auto_filter"):
                    out = run_action(
                        f"{stage_no}阶段旧流程预览",
                        lambda: api_client.legacy_round_filter(stage_no, filter_payload),
                        lambda: pipeline.filter_round_results(
                            round_no=stage_no,
                            sharpe_min=float(sharpe_min),
                            fitness_min=float(fitness_min),
                            turnover_max=float(turnover_max),
                            independent_mode=independent_mode,
                            start_date=start_date.isoformat(),
                            end_date=end_date.isoformat(),
                            limit=1500,
                        ),
                    )
                    st.json(out)
                    st.info("这一步只做兼容性预览，不再把结果写成淘汰/通过状态。")

            preview_rows = st.session_state.get(f"stage{stage_no}_preview_rows", [])
            st.markdown("**筛选结果**")
            if preview_rows:
                pdf = pd.DataFrame(preview_rows)
                if not pdf.empty:
                    pass_cnt = int(pdf["pass_by_rule"].astype(bool).sum()) if "pass_by_rule" in pdf.columns else 0
                    total_cnt = int(len(pdf))
                    m1, m2 = st.columns(2)
                    with m1:
                        st.metric("筛选命中", pass_cnt)
                    with m2:
                        st.metric("候选总数", total_cnt)
                    if pdf.empty:
                        st.info("本次没有筛选到候选记录，请调整阈值后再试。")
                    else:
                        pdf.insert(0, "选择", False)
                        if "suggested_keep" in pdf.columns:
                            pdf["选择"] = pdf["suggested_keep"].astype(bool)
                        show_cols = [
                            "选择", "candidate_id", "template_id", "pattern_id", "brain_alpha_id",
                            "sharpe", "fitness", "turnover", "margin", "returns", "drawdown",
                            "self_correlation", "production_correlation", "candidate_status",
                            "pass_by_rule", "suggested_keep", "score", "result_date", "expression",
                        ]
                        show_cols = [c for c in show_cols if c in pdf.columns]
                        edit_df = pdf[show_cols].rename(
                            columns={
                                "candidate_id": "候选ID",
                                "template_id": "模板ID",
                                "pattern_id": "模式ID",
                                "brain_alpha_id": "平台AlphaID",
                                "turnover": "Turnover",
                                "margin": "Margin",
                                "returns": "Returns",
                                "drawdown": "Drawdown",
                                "self_correlation": "自相关",
                                "production_correlation": "生产相关",
                                "candidate_status": "当前状态",
                                "pass_by_rule": "条件通过",
                                "suggested_keep": "剪枝建议保留",
                                "score": "综合分",
                                "result_date": "结果日期",
                                "expression": "表达式",
                            }
                        )
                        if "当前状态" in edit_df.columns:
                            edit_df["当前状态"] = edit_df["当前状态"].map(zh_status)
                        edited = st.data_editor(
                            edit_df,
                            width="stretch",
                            hide_index=True,
                            key=f"stage{stage_no}_editor",
                            disabled=[c for c in edit_df.columns if c not in ("选择",)],
                        )
                        selected_ids = edited.loc[edited["选择"] == True, "候选ID"].tolist() if "候选ID" in edited.columns else []
                        st.session_state[f"stage{stage_no}_selected_ids"] = [int(x) for x in selected_ids]
                        st.markdown("**策略配置（先筛选，再配置）**")
                        if stage_no in (2, 3, 4):
                            target_stage = stage_no
                            catalog = read_data(
                                f"{stage_no}阶段策略配置",
                                lambda: api_client.get_strategy_profiles(target_stage),
                                lambda: pipeline.get_stage_strategy_profiles(target_stage),
                            )
                            profiles = catalog.get("profiles", {}) if isinstance(catalog, dict) else {}
                            if profiles:
                                profile_ids = list(profiles.keys())
                                default_pid = catalog.get("default", profile_ids[0])
                                pidx = profile_ids.index(default_pid) if default_pid in profile_ids else 0
                                selected_pid = st.selectbox(
                                    f"{stage_no}阶段工厂策略",
                                    options=profile_ids,
                                    index=pidx,
                                    key=f"stage{stage_no}_strategy_profile",
                                    format_func=lambda x: str(profiles.get(x, {}).get("label", x)),
                                )
                                pdesc = str(profiles.get(selected_pid, {}).get("desc", "")).strip()
                                if pdesc:
                                    st.caption(pdesc)
                                strategy_options = {"profile_id": selected_pid}
                            else:
                                st.caption("当前阶段未配置策略注册项，使用默认策略。")
                                strategy_options = {}
                        s1, s2 = st.columns(2)
                        with s1:
                            st.caption(f"{stage_no}阶段已选中 {len(selected_ids)} 条")
                        with s2:
                            if stage_no < 4:
                                if st.button(f"{stage_no}.2 按策略生成新表达式", width="stretch", key=f"btn_stage{stage_no}_promote"):
                                    out = run_action(
                                        f"{stage_no}阶段晋级",
                                        lambda: api_client.promote_round(stage_no, selected_ids, strategy_options),
                                        lambda: pipeline.promote_selected_round_candidates(
                                            round_no=stage_no,
                                            selected_ids=selected_ids,
                                            strategy_options=strategy_options,
                                        )
                                    )
                                    st.json(out)
                                    selected_strategy_label = out.get("selected_strategy_label") or out.get("stage_strategy") or ""
                                    if selected_strategy_label:
                                        st.caption(f"已应用策略：{selected_strategy_label}")
                                    generated_preview = out.get("generated_preview") or []
                                    if generated_preview:
                                        with st.expander("策略生成表达式列表", expanded=True):
                                            gdf = pd.DataFrame(generated_preview)
                                            if not gdf.empty and "settings" in gdf.columns:
                                                gdf["settings"] = gdf["settings"].apply(
                                                    lambda x: json.dumps(x, ensure_ascii=False, sort_keys=True)
                                                    if isinstance(x, dict)
                                                    else x
                                                )
                                            if not gdf.empty:
                                                show_gcols = [
                                                    c for c in [
                                                        "parent_candidate_id",
                                                        "strategy_profile_label",
                                                        "strategy_profile_id",
                                                        "tag",
                                                        "expression",
                                                        "settings",
                                                    ]
                                                    if c in gdf.columns
                                                ]
                                                st.dataframe(gdf[show_gcols], width="stretch", hide_index=True)
                                    inserted_ids = [int(x) for x in out.get("inserted_candidate_ids", []) if int(x) > 0]
                                    if inserted_ids:
                                        st.session_state[f"stage{stage_no}_selected_ids"] = inserted_ids
                                        st.session_state[f"stage{stage_no}_adjustment_blocked"] = False
                                        st.success(f"已写入新表达式 {len(inserted_ids)} 条，后续入队已切换为新候选。")
                                    else:
                                        st.session_state[f"stage{stage_no}_selected_ids"] = []
                                        st.session_state[f"stage{stage_no}_adjustment_blocked"] = True
                                        st.warning("本次策略调整没有写入新表达式（可能全部重复），请先调整策略再继续。")
                            else:
                                st.info("第4阶段为终轮，不再晋级。")
            else:
                st.info(f"{stage_no}阶段请先点击“{stage_no}.1 按条件生成筛选列表”。")
                if stage_no in (2, 3):
                    st.caption("策略调整功能保留：生成筛选列表后会显示在结果区下方。")

            st.markdown("**执行区**")
            q1, q2 = st.columns(2)
            with q1:
                queue_limit = st.number_input(
                    f"{stage_no}阶段入队上限",
                    min_value=10,
                    max_value=1000,
                    value=120,
                    step=10,
                    key=f"stage{stage_no}_queue_limit",
                )
            with q2:
                run_limit = st.number_input(
                    f"{stage_no}阶段回测上限",
                    min_value=10,
                    max_value=1000,
                    value=120,
                    step=10,
                    key=f"stage{stage_no}_run_limit",
                )

            a1, a2 = st.columns(2)
            with a1:
                if st.button(f"{stage_no}.3 本阶段入队", width="stretch", key=f"btn_stage{stage_no}_queue"):
                    if st.session_state.get(f"stage{stage_no}_adjustment_blocked"):
                        st.error("本阶段策略调整没有写入新表达式，不能继续拿旧表达式入队。请先重新配置策略。")
                        st.stop()
                    selected_for_queue = st.session_state.get(f"stage{stage_no}_selected_ids", [])
                    if selected_for_queue:
                        out = run_action(
                            f"{stage_no}阶段选中入队",
                            lambda: api_client.queue_selected(selected_for_queue, mode="single"),
                            lambda: pipeline.queue_selected_candidates(selected_ids=selected_for_queue, mode="single"),
                        )
                        out["queue_mode"] = "selected_ids"
                        out["selected_count"] = len(selected_for_queue)
                    else:
                        out = run_action(
                            f"{stage_no}阶段入队",
                            lambda: api_client.queue_round(stage_no, int(queue_limit), mode="single"),
                            lambda: pipeline.queue_round_candidates(round_no=stage_no, limit=int(queue_limit), mode="single"),
                        )
                        out["queue_mode"] = "round_generated_pool"
                    st.json(out)
            with a2:
                if st.button(f"{stage_no}.4 执行本阶段回测", width="stretch", key=f"btn_stage{stage_no}_run"):
                    if not st.session_state.dry_run and not brain_ready():
                        st.error("真实模式需要先完成 BRAIN 登录。")
                    else:
                        with st.spinner(f"正在提交第{stage_no}阶段回测并等待 BRAIN 模拟结果..."):
                            out = run_action(
                                f"{stage_no}阶段回测",
                                lambda: api_client.run_round_backtest(stage_no, int(run_limit), bool(st.session_state.dry_run)),
                                lambda: pipeline.run_round_backtest(
                                    round_no=stage_no,
                                    limit=int(run_limit),
                                    dry_run=st.session_state.dry_run,
                                ),
                            )
                        show_backtest_feedback(out, label=f"第{stage_no}阶段回测")

    for stage in [2, 3, 4]:
        render_stage(stage)
        st.divider()

    st.divider()
    st.subheader("轮次运行日志")
    logs = read_data(
        "轮次运行日志",
        lambda: api_client.get_round_logs(limit=200),
        lambda: [dict(r) for r in db.list_round_run_logs(limit=200)],
    )
    if logs:
        ldf = pd.DataFrame([dict(r) for r in logs])
        ldf.rename(
            columns={
                "run_id": "日志ID",
                "round_no": "轮次",
                "action": "动作",
                "params_json": "参数",
                "result_json": "结果",
                "created_at": "时间",
            },
            inplace=True,
        )
        st.dataframe(ldf, width="stretch", hide_index=True)
    else:
        st.info("暂无轮次日志。")

with tab_results:
    st.subheader("回测结果")
    with st.expander("阈值筛选并推进状态", expanded=False):
        f1, f2, f3 = st.columns(3)
        with f1:
            sharpe_min = st.number_input("Sharpe 最小值", value=1.25, step=0.05)
        with f2:
            fitness_min = st.number_input("Fitness 最小值", value=1.00, step=0.05)
        with f3:
            turnover_max = st.number_input("Turnover 最大值", value=0.70, step=0.05)
        c1, c2, c3 = st.columns(3)
        with c1:
            source_status = st.selectbox(
                "来源状态",
                options=[statuses.REPAIR_NEEDED, statuses.QUEUED, statuses.CHECK_FAILED],
                index=0,
            )
        with c2:
            target_status = st.selectbox(
                "目标状态",
                options=[statuses.CHECK_READY, statuses.REPAIR_NEEDED],
                index=0,
            )
        with c3:
            filter_limit = st.number_input("扫描上限", min_value=50, max_value=2000, value=500, step=50)
        if st.button("执行阈值筛选推进", width="stretch"):
            out = run_action(
                "阈值筛选推进",
                lambda: api_client.apply_result_thresholds(
                    sharpe_min=float(sharpe_min),
                    fitness_min=float(fitness_min),
                    turnover_max=float(turnover_max),
                    source_status=source_status,
                    target_status=target_status,
                    limit=int(filter_limit),
                ),
                lambda: pipeline.apply_result_thresholds(
                    sharpe_min=float(sharpe_min),
                    fitness_min=float(fitness_min),
                    turnover_max=float(turnover_max),
                    source_status=source_status,
                    target_status=target_status,
                    limit=int(filter_limit),
                ),
            )
            st.json(out)

    rows = read_data(
        "回测结果",
        lambda: api_client.get_results_recent(limit=500),
        lambda: [dict(r) for r in db.list_backtest_results(limit=500)],
    )
    if rows:
        df = pd.DataFrame([dict(r) for r in rows])
        if "result_status" in df.columns:
            df["状态"] = df["result_status"].map(zh_status)
        elif "status" in df.columns:
            df["状态"] = df["status"].map(zh_status)
        rename_map = {
            "result_id": "结果ID",
            "candidate_id": "候选ID",
            "brain_alpha_id": "平台AlphaID",
            "sharpe": "Sharpe",
            "fitness": "Fitness",
            "turnover": "Turnover",
            "margin": "Margin",
            "returns": "Returns",
            "drawdown": "Drawdown",
            "self_correlation": "自相关",
            "production_correlation": "生产相关",
            "status": "状态码",
            "result_status": "状态码",
            "created_at": "创建时间",
            "result_created_at": "创建时间",
            "updated_at": "更新时间",
        }
        df.rename(columns={k: v for k, v in rename_map.items() if k in df.columns}, inplace=True)
        st.dataframe(df, width="stretch", hide_index=True)
        if not df.empty:
            st.metric("平均 Sharpe", f"{df['sharpe'].dropna().mean():.3f}" if "sharpe" in df else "n/a")
            st.metric("平均 Fitness", f"{df['fitness'].dropna().mean():.3f}" if "fitness" in df else "n/a")
    else:
        st.info("暂无回测结果。")

with tab_repair:
    st.subheader("修复队列构建")
    col_r1, col_r2 = st.columns(2)
    with col_r1:
        build_limit = st.number_input("修复构建上限", min_value=10, max_value=500, value=120, step=10)
        if st.button("构建修复队列", width="stretch"):
            out = run_action(
                "构建修复队列",
                lambda: api_client.build_repair_queue(limit=int(build_limit)),
                lambda: pipeline.build_repair_queue(limit=int(build_limit)),
            )
            if "reason_stats" in out:
                out["reason_stats"] = {zh_reason(k): v for k, v in out["reason_stats"].items()}
            st.json(out)
    with col_r2:
        rows = read_data(
            "修复队列",
            lambda: api_client.get_repair_queue(limit=500),
            lambda: [dict(r) for r in db.list_repair_queue(limit=500)],
        )
        if rows:
            rdf = pd.DataFrame([dict(r) for r in rows])
            if "reason" in rdf.columns:
                rdf["原因"] = rdf["reason"].map(zh_reason)
            if "status" in rdf.columns:
                rdf["状态"] = rdf["status"].map(zh_status)
            rdf.rename(
                columns={
                    "repair_id": "修复ID",
                    "candidate_id": "候选ID",
                    "reason": "原因码",
                    "action_plan_json": "修复动作",
                    "status": "状态码",
                    "created_at": "创建时间",
                    "updated_at": "更新时间",
                },
                inplace=True,
            )
            st.dataframe(rdf, width="stretch", hide_index=True)
        else:
            st.info("暂无修复项。")

with tab_submit:
    st.subheader("提交检查")
    col_s1, col_s2 = st.columns(2)
    with col_s1:
        check_limit = st.number_input("检查上限", min_value=10, max_value=500, value=100, step=10)
        if st.button("执行提交检查", width="stretch"):
            if not st.session_state.dry_run and not brain_ready():
                st.error("真实模式需要先完成 BRAIN 登录。")
            else:
                out = run_action(
                    "执行提交检查",
                    lambda: api_client.run_submission_checks(limit=int(check_limit), dry_run=bool(st.session_state.dry_run)),
                    lambda: pipeline.run_submission_checks(limit=int(check_limit), dry_run=st.session_state.dry_run),
                )
                st.json(out)
    with col_s2:
        checks = read_data(
            "提交检查列表",
            lambda: api_client.get_submission_checks(limit=500),
            lambda: [dict(r) for r in db.list_submission_checks(limit=500)],
        )
        if checks:
            cdf = pd.DataFrame([dict(r) for r in checks])
            if "check_status" in cdf.columns:
                cdf["检查状态"] = cdf["check_status"].map(zh_status)
            cdf.rename(
                columns={
                    "check_id": "检查ID",
                    "candidate_id": "候选ID",
                    "check_status": "检查状态码",
                    "self_correlation": "自相关",
                    "production_correlation": "生产相关",
                    "payload_json": "详情",
                    "created_at": "创建时间",
                    "updated_at": "更新时间",
                },
                inplace=True,
            )
            st.dataframe(cdf, width="stretch", hide_index=True)
        else:
            st.info("暂无提交检查结果。")

    st.divider()
    st.subheader("可提交优先榜")
    ranking = read_data(
        "可提交优先榜",
        lambda: api_client.get_submission_ranking(limit=300),
        lambda: pipeline.submission_ranking(limit=300),
    )
    if ranking:
        rdf = pd.DataFrame(ranking)
        action_zh = {"submit": "建议提交", "watch": "建议观察", "repair": "建议修复", "check": "等待检查"}
        if "check_status" in rdf.columns:
            rdf["检查状态"] = rdf["check_status"].map(zh_status)
        if "recommended_action" in rdf.columns:
            rdf["推荐动作"] = rdf["recommended_action"].map(lambda x: action_zh.get(x, x))
        rdf.rename(
            columns={
                "candidate_id": "候选ID",
                "template_id": "模板ID",
                "pattern_id": "模式ID",
                "brain_alpha_id": "平台AlphaID",
                "sharpe": "Sharpe",
                "fitness": "Fitness",
                "turnover": "Turnover",
                "margin": "Margin",
                "self_correlation": "自相关",
                "production_correlation": "生产相关",
                "check_status": "检查状态码",
                "score": "综合分",
                "recommended_action": "推荐动作码",
            },
            inplace=True,
        )
        st.dataframe(rdf, width="stretch", hide_index=True)
    else:
        st.info("暂无可排名候选。")

with tab_reports:
    st.subheader("报告")
    if st.button("生成 Markdown 报告", width="stretch"):
        out = run_action(
            "生成报告",
            api_client.generate_report,
            lambda: {"path": str(pipeline.export_markdown_report(paths.reports_dir))},
        )
        path = out.get("path", "")
        st.success(f"报告已生成：{path}")
    existing = sorted(paths.reports_dir.glob("fusion_report_*.md"), reverse=True)
    if existing:
        data = [{"file": str(p), "size": p.stat().st_size} for p in existing[:30]]
        st.dataframe(pd.DataFrame(data), width="stretch", hide_index=True)
    else:
        st.info("暂无报告。")

with tab_jobs:
    st.caption("高级调试区：只看任务日志，不作为主流程操作入口。")
    st.subheader("回测任务")
    col_live1, col_live2, col_live3 = st.columns(3)
    with col_live1:
        auto_refresh = st.toggle("自动刷新日志", value=False, key="jobs_auto_refresh")
    with col_live2:
        refresh_sec = st.number_input("刷新间隔(秒)", min_value=2, max_value=30, value=5, step=1, key="jobs_refresh_sec")
    with col_live3:
        st.caption("如果回测正在进行，建议打开自动刷新。")
    if auto_refresh:
        try:
            st.autorefresh(interval=int(refresh_sec * 1000), key="jobs_live_autorefresh")
        except Exception:
            st.caption("当前环境不支持自动刷新，请手动点击侧边栏“刷新”。")

    st.divider()
    st.markdown("**实时日志监控**")
    live_failed = read_data(
        "错误流",
        lambda: api_client.get_recent_errors(limit=50),
        lambda: [dict(r) for r in candidate_repo.live_failures(limit=50)],
    )
    live_results = read_data(
        "结果流",
        lambda: api_client.get_results_recent(limit=50),
        lambda: [dict(r) for r in result_repo.live_results(limit=50)],
    )
    live_status_counts = read_data(
        "候选状态快照",
        lambda: api_client.get_dashboard_overview().get("status_counts", {}),
        lambda: candidate_repo.status_counts(),
    )
    live_status = [
        {"status": status, "cnt": cnt}
        for status, cnt in sorted(live_status_counts.items(), key=lambda item: item[1], reverse=True)
    ]
    s1, s2, s3 = st.columns(3)
    s1.metric("失败候选", len(live_failed))
    s2.metric("最近结果条数", len(live_results))
    s3.metric("当前状态类型数", len(live_status))

    with st.expander("错误流（最新50条）", expanded=True):
        if live_failed:
            fdf = pd.DataFrame([dict(r) for r in live_failed])
            if "reject_reason" in fdf.columns:
                fdf["错误信息"] = fdf["reject_reason"].map(zh_reason)
            fdf.rename(
                columns={
                    "candidate_id": "候选ID",
                    "status": "状态码",
                    "reject_reason": "错误码",
                    "updated_at": "时间",
                },
                inplace=True,
            )
            st.dataframe(fdf, width="stretch", hide_index=True, height=220)
        else:
            st.success("暂无错误。")

    with st.expander("结果流（最新50条）", expanded=False):
        if live_results:
            rdf = pd.DataFrame([dict(r) for r in live_results])
            if "status" in rdf.columns:
                rdf["状态"] = rdf["status"].map(zh_status)
            if "result_status" in rdf.columns:
                rdf["状态"] = rdf["result_status"].map(zh_status)
            rdf.rename(
                columns={
                    "result_id": "结果ID",
                    "candidate_id": "候选ID",
                    "brain_alpha_id": "平台AlphaID",
                    "sharpe": "Sharpe",
                    "fitness": "Fitness",
                    "turnover": "Turnover",
                    "status": "状态码",
                    "result_status": "状态码",
                    "created_at": "时间",
                    "result_created_at": "时间",
                },
                inplace=True,
            )
            st.dataframe(rdf, width="stretch", hide_index=True, height=260)
        else:
            st.info("暂无回测结果。")

    with st.expander("候选状态快照", expanded=False):
        if live_status:
            sdf = pd.DataFrame([dict(r) for r in live_status])
            sdf["状态"] = sdf["status"].map(zh_status)
            sdf.rename(columns={"status": "状态码", "cnt": "数量"}, inplace=True)
            st.dataframe(sdf[["状态", "状态码", "数量"]], width="stretch", hide_index=True, height=220)
        else:
            st.info("暂无状态数据。")

    jobs_payload = read_data(
        "任务列表",
        lambda: api_client.get_dashboard_jobs(limit=100),
        lambda: {"simulation_jobs": [dict(r) for r in db.list_simulation_jobs()], "round_runs": []},
    )
    jobs = jobs_payload.get("simulation_jobs", []) if isinstance(jobs_payload, dict) else jobs_payload
    if jobs:
        df = pd.DataFrame([dict(r) for r in jobs])
        if "status" in df.columns:
            df["状态"] = df["status"].map(zh_status)
        df.rename(
            columns={
                "job_id": "任务ID",
                "mode": "模式",
                "candidate_ids_json": "候选ID列表",
                "status": "状态码",
                "external_job_ref": "外部任务引用",
                "progress_url": "进度URL",
                "error_message": "错误信息",
                "created_at": "创建时间",
                "updated_at": "更新时间",
            },
            inplace=True,
        )
        st.dataframe(df, width="stretch", hide_index=True)
    else:
        st.info("暂无任务。")

with tab_candidates:
    st.caption("高级调试区：只用于查明细。主流程不要在这里手工挑选。")
    st.subheader("候选浏览")
    status_options = [
        statuses.GENERATED,
        statuses.QUEUED,
        statuses.ROUND_DONE,
        statuses.ROUND_FILTERED,
        statuses.ROUND_DROPPED,
        statuses.ROUND_PROMOTED,
        statuses.CHECK_READY,
        statuses.REPAIR_NEEDED,
        statuses.REJECTED,
        statuses.GOLD,
        statuses.CHECK_FAILED,
    ]
    status_label_map = {k: zh_status(k) for k in status_options}
    selected_label = st.selectbox("状态", options=[status_label_map[s] for s in status_options], index=0)
    reverse_map = {v: k for k, v in status_label_map.items()}
    status_opt = reverse_map[selected_label]
    recent_batches = read_data(
        "批次列表",
        lambda: api_client.get_batches(limit=30),
        lambda: db.list_recent_batches(limit=30),
    )
    batch_filter_opts = ["全部批次"] + recent_batches
    batch_filter = st.selectbox("批次筛选", options=batch_filter_opts, index=0 if not st.session_state.last_batch_id else (batch_filter_opts.index(st.session_state.last_batch_id) if st.session_state.last_batch_id in batch_filter_opts else 0))
    if batch_filter == "全部批次":
        rows = read_data(
            "候选列表",
            lambda: api_client.get_candidates(status=status_opt, limit=500),
            lambda: [dict(r) for r in db.fetch_candidates_by_status(status_opt, limit=500)],
        )
    else:
        rows = read_data(
            "候选列表",
            lambda: api_client.get_candidates(status=status_opt, batch_id=batch_filter, limit=500),
            lambda: [dict(r) for r in db.fetch_candidates_by_status_batch(status_opt, batch_id=batch_filter, limit=500)],
        )
    if rows:
        data = []
        for r in rows:
            item = dict(r)
            if isinstance(item.get("field_slots_json"), str):
                item["field_slots_json"] = json.loads(item["field_slots_json"])
            if isinstance(item.get("settings_json"), str):
                item["settings_json"] = json.loads(item["settings_json"])
            item["状态"] = zh_status(item.get("status", ""))
            item["拒绝原因"] = zh_reason(item.get("reject_reason", ""))
            data.append(item)
        df = pd.DataFrame(data)
        df.rename(
            columns={
                "candidate_id": "候选ID",
                "expression": "表达式",
                "template_id": "模板ID",
                "template_version": "模板版本",
                "pattern_id": "模式ID",
                "source_mode": "来源模式",
                "source_ref": "来源引用",
                "batch_id": "批次ID",
                "round_no": "轮次",
                "promoted_from_round": "晋级来源轮次",
                "field_slots_json": "字段槽位",
                "settings_json": "设置",
                "status": "状态码",
                "reject_reason": "拒绝原因码",
                "parent_candidate_id": "父候选ID",
                "stage": "阶段",
                "created_at": "创建时间",
                "updated_at": "更新时间",
            },
            inplace=True,
        )
        st.dataframe(df, width="stretch", hide_index=True)
    else:
        st.info(f"状态为 `{selected_label}` 的候选为空。")

with tab_templates:
    st.subheader("模板目录")
    templates = read_data(
        "模板目录",
        api_client.get_templates,
        lambda: [dict(r) for r in db.list_templates()],
    )
    if not templates:
        st.warning("尚未导入模板，请先点击侧边栏的“导入模板”。")
    else:
        tdf = pd.DataFrame([dict(r) for r in templates])
        if "category" in tdf.columns:
            tdf.rename(
                columns={
                    "template_id": "模板ID",
                    "template_version": "模板版本",
                    "pattern_id": "模式ID",
                    "category": "分类",
                },
                inplace=True,
            )
        st.dataframe(tdf, width="stretch", hide_index=True)
