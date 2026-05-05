"use client";

import { useCallback, useEffect, useMemo, useState } from "react";
import { DataTable } from "../components/DataTable";
import { JsonBlock } from "../components/JsonBlock";
import { Metric } from "../components/Metric";
import { DEFAULT_API_BASE, ApiError, asNumber, createApi, text, type JsonMap } from "../lib/api";

// Wrapper for number inputs that allows clearing/deleting 0
function NumInput({ value, setValue, min, max, step, style, className, placeholder, disabled }: {
  value: number; setValue: (v: number) => void;
  min?: number; max?: number; step?: number | string;
  style?: React.CSSProperties; className?: string; placeholder?: string; disabled?: boolean;
}) {
  const [draft, setDraft] = useState(String(value ?? ""));
  useEffect(() => { setDraft(String(value ?? "")); }, [value]);
  const commit = (raw: string) => {
    const n = Number(raw);
    if (!isNaN(n) && raw.trim() !== "" && raw !== "-") { setValue(n); setDraft(String(n)); } else { setDraft(String(value ?? "")); }
  };
  return (
    <input type="text" inputMode="numeric"
      value={draft} style={style} className={className} placeholder={placeholder} disabled={disabled}
      onChange={(e) => setDraft(e.target.value)}
      onBlur={(e) => commit(e.target.value)}
      onKeyDown={(e) => { if (e.key === "Enter") commit(draft); }}
    />
  );
}

const statuses = [
  "generated",
  "queued",
  "round_done",
  "round_filtered",
  "round_dropped",
  "round_promoted",
  "check_ready",
  "repair_needed",
  "rejected",
  "gold",
  "check_failed"
];

const tabs = ["仪表盘", "生成", "轮次", "结果", "修复", "提交", "监控", "系统"];

function normalizeRows(payload: unknown): JsonMap[] {
  if (Array.isArray(payload)) return payload.filter((item): item is JsonMap => typeof item === "object" && item !== null);
  if (payload && typeof payload === "object" && "results" in payload) {
    const rows = (payload as { results?: unknown }).results;
    return Array.isArray(rows) ? rows.filter((item): item is JsonMap => typeof item === "object" && item !== null) : [];
  }
  return [];
}

// 判断一个结果是否来自生成操作（包含 expanded/valid 等字段）
function isGenResult(v: unknown): v is JsonMap {
  return typeof v === "object" && v !== null && "expanded" in v && "valid" in v;
}

// 警告区：当关键计数都为 0 时给出可能原因
function ZeroWarning({ reasons }: { reasons: string[] }) {
  if (!reasons.length) return null;
  return (
    <div style={{ marginTop: 6, color: "#c62828", fontWeight: 500 }}>
      {reasons.map((r, i) => <div key={i}>{r}</div>)}
    </div>
  );
}

// 操作结果摘要面板 — 自动识别所有管道操作类型并渲染中文摘要
function OpResult({ value, label }: { value: unknown; label?: string }) {
  if (!value) return null;
  const map = value as JsonMap;

  // ── 生成类结果 ──
  if (isGenResult(value)) {
    const expanded = Number(map.expanded ?? 0);
    const valid = Number(map.valid ?? 0);
    const rejected = Number(map.rejected ?? 0);
    const inserted = Number(map.valid_inserted ?? 0);
    const duplicated = Number(map.valid_duplicated ?? 0);
    const apiLoaded = map.api_fields_loaded != null ? Number(map.api_fields_loaded) : null;
    const batchId = typeof map.batch_id === "string" ? map.batch_id : "";
    const sourceMode = typeof map.source_mode === "string" ? map.source_mode : "";

    const reasons: string[] = [];
    if (expanded === 0) reasons.push("展开 0 条：模板字段或数据集为空，请检查模板配置。");
    if (valid === 0 && expanded > 0) reasons.push("校验通过 0 条：字段不在注册表或算子/区域/延迟不合法。");
    if (expanded > 0 && inserted === 0 && duplicated > 0) reasons.push("全部与已有候选重复：请调整生成参数（Decay、中性化、时间窗口）以产生新记录。");

    return (
      <div className={`alert ${reasons.length ? "error" : "ok"}`} style={{ marginTop: 12 }}>
        <h4 style={{ margin: "0 0 8px" }}>{label || "生成结果"}</h4>
        <div style={{ display: "flex", gap: 16, flexWrap: "wrap", marginBottom: 4 }}>
          <span>展开 <b>{expanded}</b> 条</span>
          <span style={{ color: valid > 0 ? "#2e7d32" : "#c62828" }}>校验通过 <b>{valid}</b> 条</span>
          {rejected > 0 && <span style={{ color: "#c62828" }}>校验拒绝 <b>{rejected}</b> 条</span>}
          {apiLoaded != null && <span>API 加载字段 <b>{apiLoaded}</b> 个</span>}
        </div>
        <div style={{ display: "flex", gap: 16, flexWrap: "wrap", marginBottom: 4 }}>
          {inserted > 0
            ? <span style={{ color: "#2e7d32" }}>新入库 <b>{inserted}</b> 条</span>
            : (expanded > 0 && <span style={{ color: "#e65100" }}>新入库 <b>0</b> 条</span>)}
          {duplicated > 0 && <span style={{ color: "#6d4c41" }}>重复跳过 <b>{duplicated}</b> 条</span>}
          {sourceMode && <span>来源: {sourceMode}</span>}
        </div>
        {batchId && <div style={{ fontSize: "0.85em", color: "#666" }}>批次: {batchId}</div>}
        <ZeroWarning reasons={reasons} />
      </div>
    );
  }

  // ── Stage1 预筛 / 剪枝 ──
  if ("scanned" in map) {
    const scanned = Number(map.scanned ?? 0);
    const kept = Number(map.prefilter_kept ?? map.pruned_kept ?? 0);
    const dropped = Number(map.prefilter_dropped ?? map.pruned_out ?? 0);
    const groups = Number(map.groups ?? 0);
    const batchId = typeof map.batch_id === "string" ? map.batch_id : "";
    const allowedOps = Array.isArray(map.allowed_ops) ? map.allowed_ops as string[] : [];
    const allowedWins = Array.isArray(map.allowed_wins) ? map.allowed_wins as number[] : [];
    const dropReasons = (map.drop_reasons && typeof map.drop_reasons === "object") ? map.drop_reasons as Record<string, number> : null;
    const sampleExprs = Array.isArray(map.sample_drop_exprs) ? map.sample_drop_exprs as JsonMap[] : [];

    const reasons: string[] = [];
    if (scanned === 0) reasons.push("扫描 0 条：指定批次中没有 状态为「已生成」 的 round 1 候选，请确认批次ID正确或先生成候选。");
    if (scanned > 0 && kept === 0 && dropped > 0) reasons.push(`全部 ${dropped} 条被淘汰，详见下方淘汰原因。`);

    return (
      <div className={`alert ${reasons.length ? "error" : "ok"}`} style={{ marginTop: 12 }}>
        <h4 style={{ margin: "0 0 8px" }}>{label || "阶段1操作"}</h4>
        <div style={{ display: "flex", gap: 16, flexWrap: "wrap", marginBottom: 4 }}>
          <span>扫描 <b>{scanned}</b> 条</span>
          <span style={{ color: kept > 0 ? "#2e7d32" : undefined }}>保留 <b>{kept}</b> 条</span>
          {dropped > 0 && <span style={{ color: "#c62828" }}>淘汰 <b>{dropped}</b> 条</span>}
          {groups > 0 && <span>分组数 <b>{groups}</b></span>}
        </div>
        {allowedOps.length > 0 && <div style={{ fontSize: "0.85em", color: "#666" }}>允许算子: {allowedOps.join(", ")}</div>}
        {allowedWins.length > 0 && <div style={{ fontSize: "0.85em", color: "#666" }}>允许窗口: {allowedWins.join(", ")}</div>}
        {batchId && <div style={{ fontSize: "0.85em", color: "#666" }}>批次: {batchId}</div>}
        {dropReasons && Object.keys(dropReasons).length > 0 && (
          <div style={{ marginTop: 8, padding: 8, background: "#fff3f3", borderRadius: 6 }}>
            <div style={{ fontWeight: 600, marginBottom: 4 }}>淘汰原因分布：</div>
            {Object.entries(dropReasons).map(([k, v]) => <div key={k} style={{ fontSize: "0.85em" }}>{k}: <b>{v}</b> 条</div>)}
          </div>
        )}
        {sampleExprs.length > 0 && (
          <div style={{ marginTop: 8 }}>
            <div style={{ fontWeight: 600, marginBottom: 4 }}>被淘汰表达式示例：</div>
            {sampleExprs.map((s, i) => (
              <div key={i} style={{ fontSize: "0.82em", fontFamily: "monospace", color: "#666", marginBottom: 2 }}>
                [{text(s.candidate_id)}] op={text(s.parsed_op)} win={text(s.parsed_window)} | {text(s.expression)}
              </div>
            ))}
          </div>
        )}
        <ZeroWarning reasons={reasons} />
      </div>
    );
  }

  // ── 晋级结果 ──
  if ("from_round" in map && "to_round" in map) {
    const fromRound = Number(map.from_round ?? 0);
    const toRound = Number(map.to_round ?? 0);
    const generated = Number(map.generated ?? 0);
    const inserted = Number(map.inserted ?? 0);
    const duplicated = Number(map.duplicated ?? 0);
    const selected = Number(map.selected ?? 0);
    const profileLabel = typeof map.selected_strategy_label === "string" ? map.selected_strategy_label : "";

    const reasons: string[] = [];
    if (generated === 0) reasons.push("没有生成新表达式（无可晋级的候选或策略配置为空）。");
    if (generated > 0 && inserted === 0 && duplicated > 0) reasons.push("新生成的表达式全部重复，请调整策略配置。");

    return (
      <div className={`alert ${reasons.length ? "error" : "ok"}`} style={{ marginTop: 12 }}>
        <h4 style={{ margin: "0 0 8px" }}>{label || "晋级结果"}</h4>
        <div style={{ display: "flex", gap: 16, flexWrap: "wrap", marginBottom: 4 }}>
          <span>晋级方向 <b>Round {fromRound} → {toRound}</b></span>
          {selected > 0 && <span>选中 <b>{selected}</b> 条</span>}
        </div>
        <div style={{ display: "flex", gap: 16, flexWrap: "wrap", marginBottom: 4 }}>
          {generated > 0
            ? <span style={{ color: "#2e7d32" }}>生成新表达式 <b>{generated}</b> 条</span>
            : <span style={{ color: "#e65100" }}>生成新表达式 <b>0</b> 条</span>}
          {inserted > 0 && <span style={{ color: "#2e7d32" }}>入库 <b>{inserted}</b> 条</span>}
          {duplicated > 0 && <span style={{ color: "#6d4c41" }}>重复跳过 <b>{duplicated}</b> 条</span>}
        </div>
        {profileLabel && <div style={{ fontSize: "0.85em", color: "#666" }}>策略: {profileLabel}</div>}
        {Array.isArray(map.generated_preview) && (map.generated_preview as JsonMap[]).length > 0 && (
          <div style={{ marginTop: 8 }}>
            <div style={{ fontWeight: 600, marginBottom: 4 }}>策略生成表达式预览（前 20 条）：</div>
            <div style={{ maxHeight: 240, overflow: "auto" }}>
              <table className="dataTable">
                <thead><tr><th>父候选</th><th>标签</th><th>策略</th><th>表达式</th></tr></thead>
                <tbody>
                  {(map.generated_preview as JsonMap[]).slice(0, 20).map((g, i) => (
                    <tr key={i}>
                      <td>{text(g.parent_candidate_id)}</td>
                      <td style={{ fontSize: "0.82em" }}>{text(g.tag)}</td>
                      <td style={{ fontSize: "0.82em" }}>{text(g.strategy_profile_label)}</td>
                      <td style={{ maxWidth: 400, overflow: "hidden", textOverflow: "ellipsis", fontFamily: "monospace", fontSize: "0.8em" }}>{text(g.expression)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </div>
        )}
        <ZeroWarning reasons={reasons} />
      </div>
    );
  }

  // ── 入队 / 队列操作 ──
  if ("queued" in map) {
    const queued = Number(map.queued ?? 0);
    const jobId = map.job_id;
    const roundNo = (map.round_no ?? map.from_round) as number | undefined;
    const batchId = typeof map.batch_id === "string" ? map.batch_id : "";

    const reasons: string[] = [];
    if (queued === 0) {
      if (roundNo != null) reasons.push(`Round ${roundNo} 没有 状态为「已生成」 的候选可入队，请先生成或晋级。`);
      else reasons.push("没有 状态为「已生成」 的候选可入队，请先生成。");
    }

    return (
      <div className={`alert ${reasons.length ? "error" : "ok"}`} style={{ marginTop: 12 }}>
        <h4 style={{ margin: "0 0 8px" }}>{label || "入队结果"}</h4>
        <div style={{ display: "flex", gap: 16, flexWrap: "wrap" }}>
          {queued > 0 && <span style={{ color: "#2e7d32" }}>已入队 <b>{queued}</b> 条</span>}
          {queued === 0 && <span style={{ color: "#e65100" }}>入队 <b>0</b> 条</span>}
          {roundNo != null && <span>轮次 <b>{String(roundNo)}</b></span>}
          {jobId != null && <span>任务ID <b>{String(jobId)}</b></span>}
          {batchId && <span>批次 <b>{batchId}</b></span>}
        </div>
        <ZeroWarning reasons={reasons} />
      </div>
    );
  }

  // ── 回测结果 ──
  if ("processed" in map) {
    const processed = Number(map.processed ?? 0);
    const failed = Number(map.failed ?? 0);
    const checkReady = Number(map.check_ready ?? 0);
    const repairNeeded = Number(map.repair_needed ?? 0);

    const reasons: string[] = [];
    if (processed === 0) reasons.push("处理 0 条：队列中没有 状态为「已入队」 的候选，请先入队。");

    return (
      <div className={`alert ${reasons.length ? "error" : "ok"}`} style={{ marginTop: 12 }}>
        <h4 style={{ margin: "0 0 8px" }}>{label || "回测结果"}</h4>
        <div style={{ display: "flex", gap: 16, flexWrap: "wrap" }}>
          <span>处理 <b>{processed}</b> 条</span>
          {failed > 0 && <span style={{ color: "#c62828" }}>失败 <b>{failed}</b> 条</span>}
          {checkReady > 0 && <span style={{ color: "#2e7d32" }}>可提交检查 <b>{checkReady}</b> 条</span>}
          {repairNeeded > 0 && <span style={{ color: "#e65100" }}>需修复 <b>{repairNeeded}</b> 条</span>}
        </div>
        <ZeroWarning reasons={reasons} />
      </div>
    );
  }

  // ── 修复队列构建 ──
  if ("queued_repairs" in map) {
    const created = Number(map.queued_repairs ?? 0);
    const reasonStats = map.reason_stats;
    const reasons: string[] = [];
    if (created === 0) reasons.push("没有待修复候选（状态为「待修复」 的候选为空），请先运行回测。");
    return (
      <div className={`alert ${reasons.length ? "error" : "ok"}`} style={{ marginTop: 12 }}>
        <h4 style={{ margin: "0 0 8px" }}>{label || "修复队列"}</h4>
        <div style={{ display: "flex", gap: 16, flexWrap: "wrap" }}>
          {created > 0 ? <span style={{ color: "#e65100" }}>创建修复项 <b>{created}</b> 条</span> : <span style={{ color: "#2e7d32" }}>无需修复</span>}
        </div>
        {!!reasonStats && typeof reasonStats === "object" && (
          <div style={{ fontSize: "0.85em", color: "#666", marginTop: 4 }}>
            原因分布: {JSON.stringify(reasonStats)}
          </div>
        )}
        <ZeroWarning reasons={reasons} />
      </div>
    );
  }

  // ── 提交检查 ──
  if ("checked" in map) {
    const checked = Number(map.checked ?? 0);
    const passed = Number(map.passed ?? 0);
    const failed = Number(map.failed ?? 0);
    const reasons: string[] = [];
    if (checked === 0) reasons.push("检查 0 条：没有 状态为「待提交检查」 的候选，请先运行回测并通过阈值推进。");
    return (
      <div className={`alert ${reasons.length ? "error" : "ok"}`} style={{ marginTop: 12 }}>
        <h4 style={{ margin: "0 0 8px" }}>{label || "提交检查"}</h4>
        <div style={{ display: "flex", gap: 16, flexWrap: "wrap" }}>
          <span>检查 <b>{checked}</b> 条</span>
          {passed > 0 && <span style={{ color: "#2e7d32" }}>通过 <b>{passed}</b> 条</span>}
          {failed > 0 && <span style={{ color: "#c62828" }}>未通过 <b>{failed}</b> 条</span>}
        </div>
        <ZeroWarning reasons={reasons} />
      </div>
    );
  }

  // ── 筛选 / 阈值推进 ──
  if ("inspected" in map || "passed" in map) {
    const inspected = Number(map.inspected ?? 0);
    const passed = Number(map.passed ?? map.promoted ?? 0);
    const dropped = Number(map.dropped ?? 0);
    const updated = Number(map.updated_rows ?? 0);
    const reasons: string[] = [];
    if (inspected === 0 && passed === 0) reasons.push("没有匹配到符合条件的候选，请放宽筛选阈值或确认回测已执行。");
    return (
      <div className={`alert ${reasons.length ? "error" : "ok"}`} style={{ marginTop: 12 }}>
        <h4 style={{ margin: "0 0 8px" }}>{label || "筛选结果"}</h4>
        <div style={{ display: "flex", gap: 16, flexWrap: "wrap" }}>
          {inspected > 0 && <span>检查 <b>{inspected}</b> 条</span>}
          {passed > 0 && <span style={{ color: "#2e7d32" }}>通过 <b>{passed}</b> 条</span>}
          {dropped > 0 && <span style={{ color: "#c62828" }}>淘汰 <b>{dropped}</b> 条</span>}
          {updated > 0 && <span style={{ color: "#2e7d32" }}>已更新状态 <b>{updated}</b> 条</span>}
        </div>
        <ZeroWarning reasons={reasons} />
      </div>
    );
  }

  // ── 报告生成 ──
  if (typeof map.path === "string") {
    return (
      <div className="alert ok" style={{ marginTop: 12 }}>
        <h4 style={{ margin: "0 0 4px" }}>{label || "报告"}</h4>
        <div>报告已生成: <code>{map.path}</code></div>
      </div>
    );
  }

  // ── 其他 JSON ──
  return (
    <div className="alert ok" style={{ marginTop: 12 }}>
      <h4 style={{ margin: "0 0 4px" }}>{label || "操作结果"}</h4>
      <JsonBlock value={value} />
    </div>
  );
}

export default function Home() {
  const [apiBase, setApiBase] = useState(DEFAULT_API_BASE);
  const api = useMemo(() => createApi(apiBase), [apiBase]);
  const [activeTab, setActiveTab] = useState("总览");
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [lastResult, setLastResult] = useState<unknown>();
  const [lastOpLabel, setLastOpLabel] = useState("");

  const [overview, setOverview] = useState<JsonMap>({});
  const [templates, setTemplates] = useState<JsonMap[]>([]);
  const [datasets, setDatasets] = useState<JsonMap[]>([]);
  const [batches, setBatches] = useState<string[]>([]);
  const [results, setResults] = useState<JsonMap[]>([]);
  const [candidates, setCandidates] = useState<JsonMap[]>([]);
  const [repairRows, setRepairRows] = useState<JsonMap[]>([]);
  const [checks, setChecks] = useState<JsonMap[]>([]);
  const [ranking, setRanking] = useState<JsonMap[]>([]);
  const [jobs, setJobs] = useState<JsonMap[]>([]);
  const [roundRuns, setRoundRuns] = useState<JsonMap[]>([]);
  const [errors, setErrors] = useState<JsonMap[]>([]);
  const [roundLogs, setRoundLogs] = useState<JsonMap[]>([]);
  const [brainReady, setBrainReady] = useState(false);

  const [templateId, setTemplateId] = useState("");
  const [datasetId, setDatasetId] = useState("");
  const [candidateStatus, setCandidateStatus] = useState("generated");
  const [batchId, setBatchId] = useState("");
  const [roundNo, setRoundNo] = useState(2);
  const [dryRun, setDryRun] = useState(false);
  const [selectedIds, setSelectedIds] = useState("");
  const [brainForm, setBrainForm] = useState({ username: "", password: "", verify_ssl: true });
  const [brainDatasetQuery, setBrainDatasetQuery] = useState({ region: "USA", universe: "TOP3000", delay: 1 });
  const [brainDatasets, setBrainDatasets] = useState<JsonMap[]>([]);
  const [thresholds, setThresholds] = useState({
    sharpe_min: 1.1,
    fitness_min: 0.8,
    turnover_max: 0.75,
    source_status: "repair_needed",
    target_status: "check_ready"
  });
  const [previewRows, setPreviewRows] = useState<JsonMap[]>([]);
  const [checkedRows, setCheckedRows] = useState<Record<number, boolean>>({});
  const [strategyOptions, setStrategyOptions] = useState("{}");

  // 数据集生成 settings
  const [dsSettings, setDsSettings] = useState({ region: "USA", universe: "TOP3000", delay: 1, decay: 6, neutralization: "SUBINDUSTRY", truncation: 0.08 });
  const [dsWindows, setDsWindows] = useState("5,10,22,66");
  const [dsBasicOps, setDsBasicOps] = useState("rank,zscore,normalize,reverse,inverse");
  const [dsTsOps, setDsTsOps] = useState("ts_rank,ts_mean,ts_zscore,ts_delta,ts_std_dev");
  const [dsMaxFields, setDsMaxFields] = useState(40);
  const [dsMaxCandidates, setDsMaxCandidates] = useState(200);
  const [dsGenMode, setDsGenMode] = useState<"factory" | "template">("factory");
  const [dsMaxApiRecords, setDsMaxApiRecords] = useState(500);

  // 数据集来源
  const [dsSourceMode, setDsSourceMode] = useState<"api" | "local">("local");
  const [datasetTemplateId, setDatasetTemplateId] = useState("");

  // 轮次筛选条件
  const [roundFilter, setRoundFilter] = useState({
    sharpe_min: 1.10,
    fitness_min: 0.80,
    turnover_max: 0.75,
    start_date: "",
    end_date: "",
    top_n: 120,
    max_per_pattern: 40,
    independent_mode: false,
    include_reverse: false
  });
  const [roundQueueLimit, setRoundQueueLimit] = useState(120);
  const [roundRunLimit, setRoundRunLimit] = useState(120);

  // Stage1 参数
  const [stage1PrefilterLimit, setStage1PrefilterLimit] = useState(1200);
  const [stage1KeepPerField, setStage1KeepPerField] = useState(5);
  const [stage1RunLimit, setStage1RunLimit] = useState(300);
  const [stage1AllowedOps, setStage1AllowedOps] = useState("rank,zscore,normalize,ts_rank,ts_mean,ts_delta,ts_zscore,ts_std_dev");
  const [stage1AllowedWindows, setStage1AllowedWindows] = useState("5,10,22,66");

  // 策略配置
  const [strategyProfiles, setStrategyProfiles] = useState<JsonMap>({});
  const [strategyProfileId, setStrategyProfileId] = useState("");
  const [strategyProfileIds, setStrategyProfileIds] = useState<string[]>([]);

  // 修复
  const [repairLimit, setRepairLimit] = useState(120);
  const [repairStats, setRepairStats] = useState<JsonMap>({});

  // 检查
  const [checkLimit, setCheckLimit] = useState(100);

  // 数据字段列表 & 勾选
  const [dataFields, setDataFields] = useState<JsonMap[]>([]);
  const [fieldChecked, setFieldChecked] = useState<Record<string, boolean>>({});
  const [fieldSelectAll, setFieldSelectAll] = useState(true);

  // 生成的候选表达式
  const [generatedCandidates, setGeneratedCandidates] = useState<JsonMap[]>([]);

  // P2: 自动刷新
  const [autoRefresh, setAutoRefresh] = useState(false);
  const [refreshInterval, setRefreshInterval] = useState(10);

  // P2: 报告历史
  const [reportFiles, setReportFiles] = useState<JsonMap[]>([]);

  // 队列管理
  const [queueRows, setQueueRows] = useState<JsonMap[]>([]);
  const [queueStatus, setQueueStatus] = useState("");
  const [queueCheckedRows, setQueueCheckedRows] = useState<Set<string | number>>(new Set());

  // 回测结果筛选
  const [resultRoundNo, setResultRoundNo] = useState<number | undefined>(undefined);
  const [resultBatchId, setResultBatchId] = useState("");
  const [includeDryRun, setIncludeDryRun] = useState(false);
  const [showDetail, setShowDetail] = useState(false);

  const run = useCallback(
    async <T,>(label: string, fn: () => Promise<T>, options?: { quiet?: boolean }) => {
      setLoading(true);
      setError("");
      if (!options?.quiet) setNotice("");
      try {
        const value = await fn();
        if (!options?.quiet) {
          setNotice(`${label} 完成`);
          setLastResult(value);
          setLastOpLabel(label);
        }
        return value;
      } catch (err) {
        const message =
          err instanceof ApiError
            ? `${err.message}${err.status ? ` (${err.status})` : ""}`
            : err instanceof Error
              ? err.message
              : String(err);
        setError(message);
        throw err;
      } finally {
        setLoading(false);
      }
    },
    []
  );

  const refresh = useCallback(async () => {
    const [
      overviewData,
      templateData,
      datasetData,
      batchData,
      resultData,
      repairData,
      checkData,
      rankingData,
      jobData,
      errorData,
      logData,
      brainStatus
    ] = await Promise.all([
      api.overview(),
      api.templates(),
      api.datasets(),
      api.batches(50),
      api.results(200, undefined, "", false),
      api.repairQueue(200),
      api.submissionChecks(200),
      api.submissionRanking(200),
      api.jobs(100),
      api.errors(50),
      api.roundLogs(200),
      api.brainStatus()
    ]);
    setOverview(overviewData);
    setTemplates(templateData);
    setDatasets(datasetData.datasets || []);
    setBatches(batchData.batches || []);
    setResults(resultData);
    setRepairRows(repairData);
    setChecks(checkData);
    setRanking(rankingData);
    setJobs(jobData.simulation_jobs || []);
    setRoundRuns(jobData.round_runs || []);
    setErrors(errorData.errors || []);
    setRoundLogs(logData);
    setBrainReady(Boolean(brainStatus.ready));
    if (!templateId && templateData[0]?.template_id) setTemplateId(text(templateData[0].template_id));
    if (!datasetId && datasetData.datasets?.[0]?.dataset_id) setDatasetId(text(datasetData.datasets[0].dataset_id));
  }, [api, datasetId, templateId]);

  useEffect(() => {
    run("刷新", refresh, { quiet: true }).catch(() => undefined);
  }, [refresh, run]);

  useEffect(() => {
    if (activeTab === "监控") {
      api.getQueue("", "", 2000).then(rows => { setQueueRows(rows || []); }).catch(() => {});
    }
  }, [activeTab, api]);

  useEffect(() => {
    api.strategyProfiles(roundNo).then((p) => { setStrategyProfiles(p); const def = typeof p.default === "string" ? p.default : ""; setStrategyProfileId(def); setStrategyProfileIds(def ? [def] : []); }).catch(() => {});
  }, [roundNo, api]);

  useEffect(() => {
    if (!autoRefresh) return;
    const timer = setInterval(() => { run("自动刷新", refresh, { quiet: true }).catch(() => {}); }, refreshInterval * 1000);
    return () => clearInterval(timer);
  }, [autoRefresh, refreshInterval, refresh, run]);

  const loadCandidates = async () => {
    const rows = await run("候选读取", () => api.candidates(candidateStatus, batchId, 500));
    setCandidates(rows || []);
  };

  // 加载指定批次的生成候选表达式
  // 真实模式回测前检查 BRAIN 登录
  const guardBacktest = useCallback((label: string, fn: () => Promise<unknown>) => {
    if (!dryRun && !brainReady) {
      setError("真实模式需要先登录 BRAIN（系统 Tab → BRAIN 会话）。或勾选侧边栏「模拟运行」切换为本地模拟。");
      return;
    }
    run(label, fn);
  }, [dryRun, brainReady, run]);

  const loadGenCandidates = useCallback(async (genBatchId: string) => {
    if (!genBatchId) return;
    const rows = await api.candidates("generated", genBatchId, 500);
    setGeneratedCandidates(rows || []);
  }, [api]);

  // 生成后刷新 + 加载候选
  const afterGenerate = useCallback(async (result: unknown, genBatchId?: string) => {
    await refresh();
    const bid = genBatchId || (result && typeof result === "object" ? (result as JsonMap).batch_id as string : "");
    if (bid) await loadGenCandidates(bid);
  }, [refresh, loadGenCandidates]);

  const summary = (overview.summary || {}) as JsonMap;
  const statusCounts = (overview.status_counts || {}) as JsonMap;

  const commonSettings = {
    region: dsSettings.region,
    universe: dsSettings.universe,
    delay: Number(dsSettings.delay),
    decay: dsSettings.decay,
    neutralization: dsSettings.neutralization,
    truncation: dsSettings.truncation
  };

  const filterPayload = {
    sharpe_min: roundFilter.sharpe_min,
    fitness_min: roundFilter.fitness_min,
    turnover_max: roundFilter.turnover_max,
    independent_mode: roundFilter.independent_mode,
    include_reverse: roundFilter.include_reverse,
    start_date: roundFilter.start_date || undefined,
    end_date: roundFilter.end_date || undefined,
    top_n: roundFilter.top_n,
    max_per_pattern: roundFilter.max_per_pattern,
    limit: 1500
  };

  // 中文映射
  const statusZh: Record<string, string> = {
    generated: "已生成", queued: "排队中", round_done: "回测完成",
    round_filtered: "轮次筛选通过", round_dropped: "轮次筛选淘汰", round_promoted: "已晋级",
    check_ready: "待提交检查", repair_needed: "待修复", rejected: "已拒绝",
    gold: "已通过检查", check_failed: "检查未通过", failed: "失败",
    pending: "待处理", completed: "已完成", running: "运行中",
    stage1_ready: "阶段1剪枝保留", stage1_pruned_out: "阶段1剪枝淘汰",
    stage1_prefiltered: "阶段1预筛选保留", stage1_filtered_out: "阶段1预筛选淘汰",
    PASS: "通过", FAIL: "失败", UNKNOWN: "未知"
  };
  const actionZh: Record<string, string> = {
    queue: "入队", run_backtest: "执行回测", filter: "筛选", promote: "晋级",
    promote_selected: "按策略晋级", prefilter: "预筛选", prune: "剪枝",
    stage1_backtest: "阶段1回测", backtest: "回测"
  };
  const reasonZh: Record<string, string> = {
    unit_error_log_input: "单位错误：log输入未无量纲化",
    vector_without_vec_operator: "向量字段未使用vec算子",
    field_not_in_registry: "字段不在注册表",
    invalid_region: "市场区域非法", invalid_universe: "股票池非法",
    invalid_delay: "延迟参数非法", missing_template_id: "缺少模板ID",
    HIGH_TURNOVER: "高换手", LOW_FITNESS: "低Fitness", LOW_SHARPE: "低Sharpe",
    LOW_TURNOVER: "低换手", NEAR_MISS_FITNESS: "Fitness接近阈值",
    NEAR_MISS_SHARPE: "Sharpe接近阈值", OTHER: "其他"
  };
  const s = (v: unknown) => statusZh[String(v ?? "")] || String(v ?? "");
  const a = (v: unknown) => actionZh[String(v ?? "")] || String(v ?? "");
  const r = (v: unknown) => reasonZh[String(v ?? "")] || String(v ?? "");

  return (
    <main>
      <aside>
        <div className="brand">
          <div className="mark">AF</div>
          <div>
            <h1>Alpha Fusion</h1>
            <p>FastAPI Console</p>
          </div>
        </div>
        <label className="field">
          <span>FastAPI 地址</span>
          <input value={apiBase} onChange={(event) => setApiBase(event.target.value)} />
        </label>
        <div className="statusLine">
          <span className={brainReady ? "dot ok" : "dot"} />
          BRAIN {brainReady ? "已连接" : "未连接"}
        </div>
        <button className="primary" onClick={() => run("刷新", refresh)}>
          刷新全部
        </button>
        <nav>
          {tabs.map((tab) => (
            <button key={tab} className={activeTab === tab ? "active" : ""} onClick={() => setActiveTab(tab)}>
              {tab}
            </button>
          ))}
        </nav>
      </aside>

      <section className="workspace">
        <header>
          <div>
            <h2>{activeTab}</h2>
            <p>{loading ? "正在处理请求..." : "FastAPI 驱动的前后端分离控制台"}</p>
          </div>
          <label className="toggle">
            <input type="checkbox" checked={dryRun} onChange={(event) => setDryRun(event.target.checked)} />
            模拟运行
          </label>
        </header>

        {error && <div className="alert error" onClick={() => { setError(""); }} style={{ cursor: "pointer" }}>{error}（点击关闭）</div>}
        {notice && (
          <div className="alert ok" style={{ cursor: "pointer", display: "flex", justifyContent: "space-between", alignItems: "center" }} onClick={() => setShowDetail(!showDetail)}>
            <span>{notice} {lastResult ? "— 点击查看详情" : ""}</span>
            <button onClick={(e) => { e.stopPropagation(); setNotice(""); setShowDetail(false); }} style={{ minHeight: 22, fontSize: "0.8em", padding: "0 6px" }}>✕</button>
          </div>
        )}
        {showDetail && !!lastResult && <OpResult value={lastResult} label={lastOpLabel} />}

        {activeTab === "仪表盘" && (
          <>
            <div style={{ fontSize: "0.85em", color: "#666", marginBottom: 12 }}>
              流程：<b>生成 → 轮次（Stage1预筛→剪枝→回测→Round2/3/4筛选→晋级→入队→回测）→ 结果（阈值推进）→ 修复 → 提交</b><br/>
              下方为全库统计快照，各状态含义见「状态分布」区的中文标签。
            </div>
            <div className="metrics">
              <Metric label="模板" value={asNumber(summary.templates)} />
              <Metric label="候选" value={asNumber(summary.alpha_candidates)} />
              {(() => { const sc = (overview.status_counts || {}) as Record<string, number>; return (<>
              <Metric label="排队中" value={asNumber(sc["queued"])} tone={asNumber(sc["queued"]) > 0 ? "warn" : undefined} />
              <Metric label="回测完成" value={asNumber(sc["round_done"])} />
              </>); })()}
              <Metric label="修复" value={asNumber(summary.repair_queue)} tone="warn" />
              <Metric label="检查" value={asNumber(summary.submission_checks)} />
            </div>
            <div className="grid two">
              <section className="panel">
                <h3>状态分布</h3>
                <div style={{ fontSize: "0.78em", color: "#999", marginBottom: 6 }}>
                  全库候选在各流水线状态的数量分布。
                </div>
                <div className="chips">
                  {Object.entries(statusCounts).map(([key, value]) => (
                    <span key={key}>
                      {statusZh[key] || key}: <b>{text(value)}</b>
                    </span>
                  ))}
                </div>
              </section>
            </div>
            <section className="panel">
              <h3>最近批次</h3>
              <div className="chips">
                {batches.slice(0, 10).map((batch) => (
                  <button key={batch} onClick={() => setBatchId(batch)}>{batch}</button>
                ))}
              </div>
              {batchId && <div style={{ marginTop: 6, fontSize: "0.85em" }}>追踪批次: <b>{batchId}</b></div>}
            </section>
            <section className="panel">
              <h3>拒绝/修复原因</h3>
              <div style={{ fontSize: "0.78em", color: "#999", marginBottom: 6 }}>
                生成校验拒绝和回测不达标修复的分类统计。
              </div>
              {!!(overview.rejected_reasons) && Object.keys(overview.rejected_reasons as Record<string, unknown>).length > 0 && (
                <div style={{ marginBottom: 6 }}><div style={{ fontWeight: 600, color: "var(--red)", marginBottom: 2 }}>拒绝</div>
                  <div className="chips">{Object.entries(overview.rejected_reasons as Record<string, number>).map(([k, v]) => (<span key={k} style={{ color: "var(--red)" }}>{r(k)}: {v}</span>))}</div>
                </div>
              )}
              {!!(overview.repair_reasons) && Object.keys(overview.repair_reasons as Record<string, unknown>).length > 0 && (
                <div><div style={{ fontWeight: 600, color: "var(--amber)", marginBottom: 2 }}>修复</div>
                  <div className="chips">{Object.entries(overview.repair_reasons as Record<string, number>).map(([k, v]) => (<span key={k} style={{ color: "var(--amber)" }}>{r(k)}: {v}</span>))}</div>
                </div>
              )}
            </section>
            <section className="panel">
              <h3>最新结果</h3>
              <DataTable
                rows={results.slice(0, 12)}
                columns={[
                  { key: "candidate_id", label: "候选ID" },
                  { key: "template_id", label: "模板" },
                  { key: "round_no", label: "轮次" },
                  { key: "sharpe", label: "Sharpe" },
                  { key: "fitness", label: "Fitness" },
                  { key: "turnover", label: "Turnover" },
                  { key: "candidate_status", label: "候选状态", format: s },
                  { key: "result_created_at", label: "回测时间" }
                ]}
                height={320}
              />
            </section>
          </>
        )}

        {activeTab === "主流程" && (
          <>
            <div style={{ fontSize: "0.85em", color: "#666", marginBottom: 12, lineHeight: 1.6 }}>
              建议按顺序操作：<b>1) 生成 → 2) 轮次引擎（Stage1预筛→剪枝→回测→Round2/3/4筛选→晋级→入队→回测）→ 3) 结果→阈值推进 → 4) 修复/提交检查</b>
            </div>
            {(() => { const sc = (overview.status_counts || {}) as Record<string, number>; return (
            <div className="metrics">
              <Metric label="待生成" value={asNumber(sc["generated"])} tone={asNumber(sc["generated"]) > 0 ? undefined : "warn"} />
              <Metric label="已入队" value={asNumber(sc["queued"])} />
              <Metric label="待检查" value={asNumber(sc["check_ready"])} tone={asNumber(sc["check_ready"]) > 0 ? undefined : "warn"} />
              <Metric label="待修复" value={asNumber(sc["repair_needed"])} tone="warn" />
              <Metric label="已通过" value={asNumber(sc["gold"])} />
              <Metric label="轮次完成" value={asNumber(sc["round_done"])} />
            </div>
            ); })()}
            <div className="grid two">
              <section className="panel">
                <h3>操作步骤</h3>
                <div style={{ display: "grid", gap: 8 }}>
                  {[
                    { step: "1", tab: "生成", desc: "选择模板或数据集，配置参数，生成候选表达式入库" },
                    { step: "2", tab: "轮次", desc: "Stage1预筛选→剪枝→回测，然后Round2/3/4筛选→晋级→入队→回测" },
                    { step: "3", tab: "结果", desc: "查看回测指标，调整阈值推进候选状态" },
                    { step: "4", tab: "修复", desc: "构建修复队列，排查不达标候选" },
                    { step: "5", tab: "提交", desc: "执行提交检查，查看优先榜" },
                  ].map((item) => (
                    <div key={item.step} style={{ display: "flex", gap: 8, alignItems: "flex-start", padding: "6px 0", borderBottom: "1px solid #eee" }}>
                      <span style={{ background: "var(--teal)", color: "white", borderRadius: "50%", width: 24, height: 24, display: "inline-flex", alignItems: "center", justifyContent: "center", fontSize: 13, fontWeight: 700, flexShrink: 0 }}>{item.step}</span>
                      <div>
                        <b>{item.tab}</b>
                        <div style={{ fontSize: "0.82em", color: "#666" }}>{item.desc}</div>
                      </div>
                    </div>
                  ))}
                </div>
              </section>
              <section className="panel">
                <h3>批次追踪</h3>
                <div className="chips" style={{ marginBottom: 8 }}>
                  {batches.slice(0, 8).map((batch) => (
                    <button key={batch} onClick={() => setBatchId(batch)} style={{ fontSize: "0.8em" }}>
                      {batch}
                    </button>
                  ))}
                </div>
                {batchId && <div style={{ fontSize: "0.85em", color: "#666" }}>当前批次: <b>{batchId}</b></div>}
                {!batchId && <div style={{ fontSize: "0.85em", color: "#999" }}>点击批次名开始追踪</div>}
              </section>
            </div>
          </>
        )}

        {activeTab === "模板" && (
          <section className="panel">
            <h3>模板目录</h3>
            <div style={{ fontSize: "0.82em", color: "#888", marginBottom: 8 }}>
              已导入 {templates.length} 个模板。如列表为空，请到 系统 Tab 点击「导入模板」。
            </div>
            <DataTable
              rows={templates}
              columns={[
                { key: "template_id", label: "模板ID", wide: true },
                { key: "template_version", label: "版本" },
                { key: "pattern_id", label: "模式" },
                { key: "category", label: "分类" }
              ]}
            />
          </section>
        )}

        {activeTab === "高级" && (
          <div className="grid two">
            <section className="panel">
              <h3>队列与回测</h3>
              <div style={{ fontSize: "0.82em", color: "#888", marginBottom: 8 }}>
                调试区：主流程请用「轮次」Tab。这里用于补跑或排障。
              </div>
              <div className="formRow">
                <label className="field"><span>入队上限</span>
                  <NumInput value={roundQueueLimit} setValue={setRoundQueueLimit} />
                </label>
                <label className="field"><span>回测上限</span>
                  <NumInput value={roundRunLimit} setValue={setRoundRunLimit} />
                </label>
              </div>
              <div className="actions">
                <button onClick={() => run("候选入队", () => api.queueGenerated({ batch_id: batchId, limit: roundQueueLimit, mode: "single" }).then(async (v) => (await refresh(), v)))}>
                  将已生成候选入队
                </button>
                <button onClick={() => guardBacktest("执行队列回测", () => api.runBacktestBatch({ limit: roundRunLimit, dry_run: dryRun }).then(async (v) => (await refresh(), v)))}>
                  执行队列回测
                </button>
              </div>
              <div style={{ marginTop: 8, padding: "8px 0", borderTop: "1px solid #eee" }}>
                <div style={{ fontSize: "0.82em", color: "#888", marginBottom: 6 }}>
                  后端重启后，状态为「已入队」 的候选处于中断状态。点击下方按钮只回测这些卡住的候选。
                </div>
                <button onClick={() => run("重试中断回测", async () => {
                  const queued = await api.candidates("queued", batchId, 200);
                  if (!queued.length) return { processed: 0, message: "没有中断的候选（状态为「已入队」 为空）" };
                  const ids = queued.map((r: JsonMap) => Number(r.candidate_id));
                  await api.queueSelected({ selected_ids: ids, mode: "single" });
                  return api.runBacktestBatch({ limit: ids.length, dry_run: dryRun }).then(async (v) => (await refresh(), v));
                })}>
                  重试中断回测（重新入队并执行）
                </button>
              </div>
            </section>
            <section className="panel">
              <h3>当前状态快照</h3>
              {Object.keys((overview.status_counts || {})).length > 0 && (
                <div className="chips">
                  {Object.entries((overview.status_counts || {}) as Record<string, number>).filter(([, v]) => v > 0).map(([k, v]) => (
                    <span key={k}>{statusZh[k] || k}: <b>{v}</b></span>
                  ))}
                </div>
              )}
              {!!(overview.rejected_reasons) && Object.keys(overview.rejected_reasons as Record<string, unknown>).length > 0 && (
                <div style={{ marginTop: 8 }}>
                  <div style={{ fontWeight: 600, marginBottom: 2 }}>拒绝原因</div>
                  <div className="chips">
                    {Object.entries(overview.rejected_reasons as Record<string, number>).map(([k, v]) => (
                      <span key={k} style={{ color: "var(--red)" }}>{r(k)}: {v}</span>
                    ))}
                  </div>
                </div>
              )}
              {!!(overview.repair_reasons) && Object.keys(overview.repair_reasons as Record<string, unknown>).length > 0 && (
                <div style={{ marginTop: 8 }}>
                  <div style={{ fontWeight: 600, marginBottom: 2 }}>修复原因</div>
                  <div className="chips">
                    {Object.entries(overview.repair_reasons as Record<string, number>).map(([k, v]) => (
                      <span key={k} style={{ color: "var(--amber)" }}>{r(k)}: {v}</span>
                    ))}
                  </div>
                </div>
              )}
            </section>
          </div>
        )}

        {activeTab === "生成" && (
          <div style={{ maxWidth: 900 }}>
            <details open style={{ marginBottom: 14 }}>
              <summary style={{ cursor: "pointer", fontSize: "1.05em", fontWeight: 700, padding: "8px 0" }}>模板生成</summary>
              <section className="panel" style={{ marginTop: 8 }}>
              <div style={{ fontSize: "0.8em", color: "#888", marginBottom: 8 }}>
                模板来自 config/templates.json（手写结构化 Alpha 模板）。生成后和数据集生成的候选走<b>同一套流水线</b>（轮次→结果→修复→提交）。
              </div>
              <label className="field">
                <span>模板</span>
                <select value={templateId} onChange={(event) => setTemplateId(event.target.value)}>
                  {templates.map((tpl) => (
                    <option key={text(tpl.template_id)} value={text(tpl.template_id)}>
                      {text(tpl.template_id)}
                    </option>
                  ))}
                </select>
              </label>
              <label className="field">
                <span>最大候选数</span>
                <NumInput value={dsMaxCandidates} setValue={setDsMaxCandidates} />
              </label>
              <button
                className="primary"
                onClick={() => run("模板生成", () => api.generateTemplate(templateId, dsMaxCandidates).then(async (v) => { await afterGenerate(v); return v; }))}
              >
                模板生成 + 校验 + 入库
              </button>
              <DataTable
                rows={templates}
                columns={[
                  { key: "template_id", label: "模板ID", wide: true },
                  { key: "pattern_id", label: "模式" },
                  { key: "category", label: "分类" }
                ]}
                height={300}
              />
            </section>
            </details>
            <details open style={{ marginBottom: 14 }}>
              <summary style={{ cursor: "pointer", fontSize: "1.05em", fontWeight: 700, padding: "8px 0" }}>数据集生成</summary>
              <section className="panel" style={{ marginTop: 8 }}>
              <div style={{ fontSize: "0.8em", color: "#888", marginBottom: 8 }}>
                API实时模式需先登录BRAIN。原生工厂模式直接生成，模板套用模式会按模板结构填充API字段。
              </div>
              <label className="field">
                <span>数据源</span>
                <select value={dsSourceMode} onChange={(e) => setDsSourceMode(e.target.value as "api" | "local")}>
                  <option value="local">本地注册表（兜底）</option>
                  <option value="api">API实时（推荐）</option>
                </select>
              </label>
              {dsSourceMode === "api" && (
                <>
                  <div className="formRow">
                    <label className="field">
                      <span>查询市场</span>
                      <select value={brainDatasetQuery.region} onChange={(e) => setBrainDatasetQuery({ ...brainDatasetQuery, region: e.target.value })}>
                        {["USA", "CHN", "EUR", "ASI", "GLB", "JPN", "KOR", "TWN"].map((item) => (<option key={item}>{item}</option>))}
                      </select>
                    </label>
                    <label className="field">
                      <span>股票池</span>
                      <select value={brainDatasetQuery.universe} onChange={(e) => setBrainDatasetQuery({ ...brainDatasetQuery, universe: e.target.value })}>
                        {["TOP3000", "TOP2000", "TOP1000", "ALL"].map((item) => (<option key={item}>{item}</option>))}
                      </select>
                    </label>
                    <label className="field">
                      <span>延迟</span>
                      <NumInput value={brainDatasetQuery.delay} setValue={(v) => setBrainDatasetQuery({ ...brainDatasetQuery, delay: v })} />
                    </label>
                  </div>
                  <button onClick={() => run("BRAIN 数据集列表", async () => { const payload = await api.brainDatasets(brainDatasetQuery.region, brainDatasetQuery.universe, Number(brainDatasetQuery.delay)); const rows = normalizeRows(payload.payload); setBrainDatasets(rows); return payload; })}>
                    获取 BRAIN 数据集
                  </button>
                </>
              )}
              <label className="field">
                <span>数据集</span>
                <select value={datasetId} onChange={(event) => { setDatasetId(event.target.value); setDataFields([]); setFieldChecked({}); }}>
                  {(dsSourceMode === "api" && brainDatasets.length ? brainDatasets : datasets).map((ds) => (
                    <option key={text(ds.dataset_id || ds.id)} value={text(ds.dataset_id || ds.id)}>
                      {text(ds.dataset_id || ds.id)} {text(ds.name_cn || ds.name || "")}
                    </option>
                  ))}
                </select>
              </label>
              {dsSourceMode === "api" && datasetId && (
                <>
                  <button onClick={async () => { const result = await run("获取数据字段", () => api.brainDatafields(datasetId, dsSettings.region, dsSettings.universe, dsSettings.delay, dsMaxApiRecords)); if (result) { const fields = (result.fields || []) as JsonMap[]; setDataFields(fields); const initChecked: Record<string, boolean> = {}; fields.forEach((f) => { const fid = text(f.id); if (fid) initChecked[fid] = true; }); setFieldChecked(initChecked); setFieldSelectAll(true); } }}>
                    获取数据字段（共 {dataFields.length > 0 ? dataFields.length : "?"} 个）
                  </button>
                  {dataFields.length > 0 && (() => {
                    // Group fields by type
                    const groups: Record<string, JsonMap[]> = {};
                    dataFields.forEach(f => { const t = text(f.type) || "MATRIX"; if (!groups[t]) groups[t] = []; groups[t].push(f); });
                    const groupOrder = ["MATRIX", "VECTOR", "ARRAY", "STRING", "SCALAR"];
                    const sorted = Object.keys(groups).sort((a, b) => { const ai = groupOrder.indexOf(a), bi = groupOrder.indexOf(b); return (ai >= 0 ? ai : 99) - (bi >= 0 ? bi : 99); });
                    return (
                    <div style={{ maxHeight: 300, overflowY: "auto", border: "1px solid #ddd", borderRadius: 6, padding: 8, marginTop: 4 }}>
                      <div style={{ marginBottom: 6, display: "flex", gap: 8 }}>
                        <button onClick={() => { const all: Record<string, boolean> = {}; dataFields.forEach(f => { const fid = text(f.id); if (fid) all[fid] = true; }); setFieldChecked(all); setFieldSelectAll(true); }}>全选</button>
                        <button onClick={() => { setFieldChecked({}); setFieldSelectAll(false); }}>取消全选</button>
                        <span style={{ color: "#666", fontSize: "0.85em" }}>已选 {Object.values(fieldChecked).filter(Boolean).length} / {dataFields.length}</span>
                      </div>
                      {sorted.map(ftype => {
                        const gfields = groups[ftype];
                        const gchecked = gfields.filter(f => fieldChecked[text(f.id)] !== false).length;
                        return (
                          <details key={ftype} open style={{ marginBottom: 4 }}>
                            <summary style={{ cursor: "pointer", fontWeight: 600, fontSize: "0.85em", padding: "3px 0", display: "flex", gap: 8, alignItems: "center" }}>
                              <span style={{ color: ftype === "VECTOR" ? "var(--amber)" : ftype === "MATRIX" ? "var(--teal)" : "#666" }}>{ftype}</span>
                              <span style={{ color: "#999", fontWeight: 400 }}>({gchecked}/{gfields.length})</span>
                              <button onClick={(e) => { e.preventDefault(); const next = {...fieldChecked}; gfields.forEach(f => { const fid = text(f.id); if (fid) next[fid] = gchecked < gfields.length; }); setFieldChecked(next); setFieldSelectAll(false); }} style={{ fontSize: "0.75em", padding: "2px 6px", minHeight: 22 }}>
                                {gchecked < gfields.length ? "全选" : "取消"}
                              </button>
                            </summary>
                            <div style={{ paddingLeft: 8 }}>
                              {gfields.map(f => {
                                const fid = text(f.id);
                                return (
                                  <label key={fid} style={{ display: "inline-flex", alignItems: "center", gap: 3, marginRight: 10, marginBottom: 1, fontSize: "0.82em", cursor: "pointer" }}>
                                    <input type="checkbox" checked={fieldChecked[fid] !== false} onChange={(e) => { setFieldChecked({ ...fieldChecked, [fid]: e.target.checked }); setFieldSelectAll(false); }} />
                                    {fid}
                                  </label>
                                );
                              })}
                            </div>
                          </details>
                        );
                      })}
                    </div>
                    );
                  })()}
                </>
              )}
              <div className="formRow">
                <label className="field">
                  <span>生成方式</span>
                  <select value={dsGenMode} onChange={(e) => setDsGenMode(e.target.value as "factory" | "template")}>
                    <option value="factory">原生工厂模式</option>
                    <option value="template">模板套用模式</option>
                  </select>
                </label>
                {dsGenMode === "template" && (
                  <label className="field">
                    <span>套用模板</span>
                    <select value={datasetTemplateId || templateId} onChange={(e) => setDatasetTemplateId(e.target.value)}>
                      {templates.map((tpl) => (<option key={text(tpl.template_id)} value={text(tpl.template_id)}>{text(tpl.template_id)}</option>))}
                    </select>
                  </label>
                )}
              </div>
              <div className="formRow">
                <label className="field">
                  <span>字段上限</span>
                  <NumInput value={dsMaxFields} setValue={setDsMaxFields} />
                </label>
                <label className="field">
                  <span>最大候选</span>
                  <NumInput value={dsMaxCandidates} setValue={setDsMaxCandidates} />
                </label>
                {dsSourceMode === "api" && (
                  <label className="field">
                    <span>API取数上限</span>
                    <NumInput value={dsMaxApiRecords} setValue={setDsMaxApiRecords} />
                  </label>
                )}
              </div>
              {dsGenMode === "factory" && (
                <div className="formRow">
                  <label className="field">
                    <span>时间窗口</span>
                    <input value={dsWindows} onChange={(e) => setDsWindows(e.target.value)} />
                  </label>
                  <label className="field">
                    <span>基础算子</span>
                    <input value={dsBasicOps} onChange={(e) => setDsBasicOps(e.target.value)} />
                  </label>
                  <label className="field">
                    <span>时序算子</span>
                    <input value={dsTsOps} onChange={(e) => setDsTsOps(e.target.value)} />
                  </label>
                </div>
              )}
              <div className="formRow">
                <label className="field"><span>市场</span>
                  <select value={dsSettings.region} onChange={(e) => setDsSettings({ ...dsSettings, region: e.target.value })}>
                    {["USA", "CHN", "EUR", "ASI", "GLB", "JPN", "KOR", "TWN"].map((item) => (<option key={item}>{item}</option>))}
                  </select>
                </label>
                <label className="field"><span>股票池</span>
                  <select value={dsSettings.universe} onChange={(e) => setDsSettings({ ...dsSettings, universe: e.target.value })}>
                    {["TOP3000", "TOP2000", "TOP1000", "ALL"].map((item) => (<option key={item}>{item}</option>))}
                  </select>
                </label>
                <label className="field"><span>延迟</span>
                  <NumInput value={dsSettings.delay} setValue={(v) => setDsSettings({ ...dsSettings, delay: v })} />
                </label>
              </div>
              <div className="formRow">
                <label className="field"><span>Decay</span>
                  <NumInput value={dsSettings.decay} setValue={(v) => setDsSettings({ ...dsSettings, decay: v })} />
                </label>
                <label className="field"><span>中性化</span>
                  <select value={dsSettings.neutralization} onChange={(e) => setDsSettings({ ...dsSettings, neutralization: e.target.value })}>
                    {["NONE", "MARKET", "SECTOR", "INDUSTRY", "SUBINDUSTRY"].map((item) => (<option key={item}>{item}</option>))}
                  </select>
                </label>
                <label className="field"><span>Truncation</span>
                  <NumInput value={dsSettings.truncation} setValue={(v) => setDsSettings({ ...dsSettings, truncation: v })} />
                </label>
              </div>
              <div className="actions">
                {dsSourceMode === "local" && (
                  <button onClick={() => run("本地注册表生成", () => api.generateDataset(datasetId, {
                    max_fields: dsMaxFields, basic_ops: dsBasicOps.split(",").map(s => s.trim()),
                    ts_ops: dsTsOps.split(",").map(s => s.trim()), windows: dsWindows.split(",").map(s => Number(s.trim())).filter(Boolean),
                    max_candidates: dsMaxCandidates, settings: commonSettings
                  }).then(async (v) => { await afterGenerate(v); return v; }))}>
                    本地注册表生成 + 校验 + 入库
                  </button>
                )}
                {dsSourceMode === "api" && dsGenMode === "factory" && (
                  <button onClick={() => run("API 实时生成", () => api.generateDatasetApi(datasetId, {
                    max_fields: dsMaxFields, basic_ops: dsBasicOps.split(",").map(s => s.trim()),
                    ts_ops: dsTsOps.split(",").map(s => s.trim()), windows: dsWindows.split(",").map(s => Number(s.trim())).filter(Boolean),
                    max_candidates: dsMaxCandidates, max_api_records: dsMaxApiRecords, settings: commonSettings
                  }).then(async (v) => { await afterGenerate(v); return v; }))}>
                    API 实时生成 + 校验 + 入库
                  </button>
                )}
                {dsSourceMode === "api" && dsGenMode === "template" && (
                  <button onClick={() => run("API 模板生成", () => api.generateDatasetApiTemplate(datasetId, {
                    template_id: datasetTemplateId || templateId, max_fields: dsMaxFields,
                    max_candidates: dsMaxCandidates, max_api_records: dsMaxApiRecords, settings: commonSettings
                  }).then(async (v) => { await afterGenerate(v); return v; }))}>
                    API 实时模板生成 + 校验 + 入库
                  </button>
                )}
              </div>
              <DataTable
                rows={dsSourceMode === "api" && brainDatasets.length ? brainDatasets : datasets}
                columns={[
                  { key: "dataset_id", label: "数据集ID" },
                  { key: "name_cn", label: "中文名" },
                  { key: "field_count", label: "字段数" }
                ]}
                height={200}
              />
            </section>
            </details>
            {generatedCandidates.length > 0 && (
                <section className="panel" style={{ marginTop: 12 }}>
                  <h3>生成表达式列表（{generatedCandidates.length} 条）</h3>
                  <DataTable rows={generatedCandidates} sortable height={300}
                    columns={[
                      { key: "candidate_id", label: "候选ID" },
                      { key: "expression", label: "表达式", wide: true },
                      { key: "template_id", label: "模板" },
                      { key: "round_no", label: "轮次" },
                      { key: "status", label: "状态", format: s }
                    ]}
                  />
                </section>
              )}
              <details style={{ marginTop: 12 }}>
                <summary style={{ cursor: "pointer", fontWeight: 600, fontSize: "0.95em", padding: "4px 0" }}>浏览全部候选（按状态和批次筛选）</summary>
                <div style={{ marginTop: 8 }}>
                  <div className="formRow small">
                    <label className="field"><span>状态</span>
                      <select value={candidateStatus} onChange={(e) => setCandidateStatus(e.target.value)}>
                        {statuses.map((s) => (<option key={s} value={s}>{statusZh[s] || s}</option>))}
                      </select>
                    </label>
                    <label className="field"><span>批次</span>
                      <select value={batchId} onChange={(e) => setBatchId(e.target.value)}>
                        <option value="">全部批次</option>
                        {batches.map((b) => (<option key={b} value={b}>{b}</option>))}
                      </select>
                    </label>
                    <button onClick={loadCandidates}>读取</button>
                    <button onClick={() => run("候选入队", () => api.queueGenerated({ batch_id: batchId, limit: roundQueueLimit, mode: "single" }).then(async (v) => (await refresh(), v)))}>入队</button>
                  </div>
                  <DataTable rows={candidates} sortable height={300}
                    columns={[
                      { key: "candidate_id", label: "候选ID" },
                      { key: "batch_id", label: "批次" },
                      { key: "round_no", label: "轮次" },
                      { key: "template_id", label: "模板" },
                      { key: "status", label: "状态", format: s },
                      { key: "reject_reason", label: "原因", format: r },
                      { key: "expression", label: "表达式", wide: true }
                    ]}
                  />
                </div>
              </details>
          </div>
        )}

        {activeTab === "轮次" && (
          <>
            <div className="grid three">
              <section className="panel">
                <h3>Stage1 阶段</h3>
                <div style={{ fontSize: "0.8em", color: "#888", marginBottom: 8 }}>
                  <b>1.0 预筛选</b>：按允许的算子和窗口类型过滤候选（输入框留空=不过滤），过滤后标记为「阶段1预筛选保留」。<br/>
                  <b>1.1 剪枝</b>：每个字段只保留前N个候选，避免同字段冗余，保留的标记为「阶段1剪枝保留」。<br/>
                  <b>1.2 提交回测</b>：将剪枝保留的候选提交 BRAIN（或本地模拟），完成后标记为「轮次回测完成」。
                </div>
                <label className="field">
                  <span>批次</span>
                  <select value={batchId} onChange={(event) => setBatchId(event.target.value)}>
                    <option value="">全部</option>
                    {batches.map((batch) => (
                      <option key={batch}>{batch}</option>
                    ))}
                  </select>
                </label>
                <div className="formRow">
                  <label className="field"><span>预筛扫描上限</span>
                    <NumInput value={stage1PrefilterLimit} setValue={setStage1PrefilterLimit} />
                  </label>
                  <label className="field"><span>每字段保留数</span>
                    <NumInput value={stage1KeepPerField} setValue={setStage1KeepPerField} />
                  </label>
                  <label className="field"><span>回测上限</span>
                    <NumInput value={stage1RunLimit} setValue={setStage1RunLimit} />
                  </label>
                </div>
                <label className="field"><span>允许算子（逗号分隔，空=不过滤）</span>
                  <input value={stage1AllowedOps} onChange={(e) => setStage1AllowedOps(e.target.value)} />
                </label>
                <label className="field"><span>允许窗口（逗号分隔，空=不过滤）</span>
                  <input value={stage1AllowedWindows} onChange={(e) => setStage1AllowedWindows(e.target.value)} />
                </label>
                <div className="actions">
                  <button onClick={() => run("Stage1 预筛选", () => api.stage1Prefilter({
                    batch_id: batchId, scan_limit: stage1PrefilterLimit,
                    allowed_operators: stage1AllowedOps ? stage1AllowedOps.split(",").map(s => s.trim()) : [],
                    allowed_windows: stage1AllowedWindows ? stage1AllowedWindows.split(",").map(s => Number(s.trim())).filter(Boolean) : []
                  }))}>1.0 预筛选</button>
                  <button onClick={() => run("Stage1 剪枝", () => api.stage1Prune({ batch_id: batchId, keep_per_field: stage1KeepPerField, scan_limit: stage1PrefilterLimit }))}>1.1 剪枝</button>
                  <button onClick={() => guardBacktest("Stage1 回测", () => api.stage1Backtest({ batch_id: batchId, limit: stage1RunLimit, dry_run: dryRun }).then(async (v) => (await refresh(), v)))}>1.2 提交回测</button>
                </div>
                {batchId && (() => {
                  const batchCands = candidates.filter(c => text(c.batch_id) === batchId);
                  if (!batchCands.length) return null;
                  const stats: Record<string, number> = {};
                  batchCands.forEach(c => { const s = text(c.status); stats[s] = (stats[s] || 0) + 1; });
                  return (
                    <div style={{ marginTop: 8, padding: "6px 8px", background: "#f9f9f9", borderRadius: 6, fontSize: "0.82em" }}>
                      <div style={{ fontWeight: 600, marginBottom: 4 }}>当前批次状态分布</div>
                      <div className="chips">
                        {Object.entries(stats).map(([k, v]) => (
                          <span key={k}>{statusZh[k] || k}: <b>{v}</b></span>
                        ))}
                      </div>
                    </div>
                  );
                })()}
              </section>
              <section className="panel">
                <h3>Round 2 / 3 / 4 筛选条件</h3>
                <div style={{ fontSize: "0.8em", color: "#888", marginBottom: 8 }}>
                  <b>{roundNo}.1 筛选预览</b>：按阈值生成可勾选的筛选列表（不写状态），用于预览哪些候选达标。<br/>
                  <b>{roundNo}.1.1 旧流程预览</b>：兼容旧版筛选逻辑（写状态，不推荐日常使用），仅做对比参考。<br/>
                  筛选后勾选候选 → 选策略 → 晋级 → 入队 → 回测。
                </div>
                <label className="field">
                  <span>轮次</span>
                  <select value={roundNo} onChange={async (event) => { const r = Number(event.target.value); setRoundNo(r); try { const p = await api.strategyProfiles(r); setStrategyProfiles(p); const def = typeof p.default === "string" ? p.default : ""; setStrategyProfileId(def); setStrategyProfileIds(def ? [def] : []); } catch (_) {} }}>
                    {[2, 3, 4].map((item) => (<option key={item} value={item}>Round {item}</option>))}
                  </select>
                </label>
                <div className="formRow small">
                  <label className="field"><span>Sharpe</span>
                    <NumInput step="0.05" value={roundFilter.sharpe_min} setValue={(v) => setRoundFilter({ ...roundFilter, sharpe_min: v })} />
                  </label>
                  <label className="field"><span>Fitness</span>
                    <NumInput step="0.05" value={roundFilter.fitness_min} setValue={(v) => setRoundFilter({ ...roundFilter, fitness_min: v })} />
                  </label>
                  <label className="field"><span>Turnover</span>
                    <NumInput step="0.05" value={roundFilter.turnover_max} setValue={(v) => setRoundFilter({ ...roundFilter, turnover_max: v })} />
                  </label>
                </div>
                <div className="formRow">
                  <label className="field"><span>开始日期</span>
                    <input type="datetime-local" value={roundFilter.start_date} onChange={(e) => setRoundFilter({ ...roundFilter, start_date: e.target.value })} />
                  </label>
                  <label className="field"><span>结束日期</span>
                    <input type="datetime-local" value={roundFilter.end_date} onChange={(e) => setRoundFilter({ ...roundFilter, end_date: e.target.value })} />
                  </label>
                </div>
                <div style={{ fontSize: "0.78em", color: "#999", marginBottom: 4 }}>
                  支持精确到分钟（如 2026-05-04T13:30）。留空则不限制。基于回测完成时间筛选。
                </div>
                <div className="formRow small">
                  <label className="field"><span>TopN</span>
                    <NumInput value={roundFilter.top_n} setValue={(v) => setRoundFilter({ ...roundFilter, top_n: v })} />
                  </label>
                  <label className="field"><span>每模式上限</span>
                    <NumInput value={roundFilter.max_per_pattern} setValue={(v) => setRoundFilter({ ...roundFilter, max_per_pattern: v })} />
                  </label>
                </div>
                <label className="toggle" style={{ whiteSpace: "normal" }}>
                  <input type="checkbox" checked={roundFilter.independent_mode} onChange={(e) => setRoundFilter({ ...roundFilter, independent_mode: e.target.checked })} style={{ flexShrink: 0 }} />
                  独立筛选（不依赖上一阶段回测）
                </label>
                <label className="toggle" style={{ whiteSpace: "normal", lineHeight: 1.4 }}>
                  <input type="checkbox" checked={roundFilter.include_reverse} onChange={(e) => setRoundFilter({ ...roundFilter, include_reverse: e.target.checked })} style={{ flexShrink: 0 }} />
                  反向筛选（Sharpe ≤ -阈值 且 Fitness ≤ -阈值 也通过，表达式自动取反）
                </label>
                <div className="actions">
                  <button onClick={async () => { const rows = await run("筛选预览", () => api.previewRound(roundNo, filterPayload)); setPreviewRows(rows || []); setCheckedRows({}); }}>
                    {roundNo}.1 按条件生成筛选列表
                  </button>
                  <button onClick={() => run("旧流程预览", () => api.legacyRound(roundNo, filterPayload))}>
                    {roundNo}.1.1 兼容旧流程预览
                  </button>
                </div>
              </section>
              <section className="panel">
                <h3>策略配置 & 执行区</h3>
                <div style={{ fontSize: "0.8em", color: "#888", marginBottom: 8 }}>
                  选策略后点「晋级」会按策略配置生成新表达式变体。不选策略则使用默认策略。Round 4为终轮，不再晋级。
                </div>
                <div style={{ marginBottom: 10 }}>
                  <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", marginBottom: 4 }}>
                    <span style={{ fontSize: "0.85em", fontWeight: 600 }}>策略</span>
                    <div style={{ display: "flex", gap: 4 }}>
                      <button onClick={() => { const all = Object.keys((strategyProfiles.profiles || {}) as Record<string, JsonMap>); setStrategyProfileIds(all); }} style={{ fontSize: "0.72em", padding: "2px 6px", minHeight: 22, borderRadius: 4 }}>全选</button>
                      <button onClick={() => { const def = typeof strategyProfiles.default === "string" ? strategyProfiles.default : ""; setStrategyProfileIds(def ? [def] : []); }} style={{ fontSize: "0.72em", padding: "2px 6px", minHeight: 22, borderRadius: 4 }}>默认</button>
                      <button onClick={() => setStrategyProfileIds([])} style={{ fontSize: "0.72em", padding: "2px 6px", minHeight: 22, borderRadius: 4 }}>清空</button>
                    </div>
                  </div>
                  <div style={{ display: "flex", flexWrap: "wrap", gap: 6 }}>
                    {(Object.entries((strategyProfiles.profiles || {}) as Record<string, JsonMap>)).map(([pid, p]) => {
                      const checked = strategyProfileIds.includes(pid);
                      return (
                        <button
                          key={pid}
                          onClick={() => checked ? setStrategyProfileIds(strategyProfileIds.filter(x => x !== pid)) : setStrategyProfileIds([...strategyProfileIds, pid])}
                          title={text(p.desc || "")}
                          style={{
                            padding: "4px 10px", borderRadius: 6, fontSize: "0.8em", fontWeight: checked ? 600 : 400,
                            border: checked ? "2px solid var(--teal)" : "1px solid var(--line)",
                            background: checked ? "#e6f3f1" : "var(--surface)", color: checked ? "var(--teal-dark)" : "var(--ink)",
                            cursor: "pointer", transition: "all 0.15s", minHeight: 28
                          }}
                        >
                          {text(p.label || pid)}
                        </button>
                      );
                    })}
                  </div>
                  {strategyProfileIds.length > 0 && (
                    <div style={{ marginTop: 6, padding: "6px 8px", background: "#f8faf9", borderRadius: 6, border: "1px solid #e0e8e5", fontSize: "0.82em" }}>
                      <div style={{ fontWeight: 600, marginBottom: 4 }}>
                        已选 {strategyProfileIds.length} 个策略，晋级时将合并所有变体
                      </div>
                      {strategyProfileIds.map(pid => {
                        const p = ((strategyProfiles.profiles || {}) as Record<string, JsonMap>)[pid];
                        if (!p) return null;
                        const rn2 = Number(roundNo);
                        return (
                          <div key={pid} style={{ marginBottom: 6, padding: "4px 0", borderBottom: "1px solid #e8ece9" }}>
                            <div style={{ fontWeight: 600, color: "var(--teal-dark)" }}>{text(p.label || pid)}</div>
                            <div style={{ color: "#555", marginBottom: 2 }}>{text(p.desc || "")}</div>
                            {(() => {
                              const parts: string[] = [];
                              if (rn2 === 2) {
                                if (Array.isArray(p.group_ops)) parts.push(`算子: ${(p.group_ops as string[]).join(" · ")}`);
                                if (Array.isArray(p.groups)) parts.push(`分组: ${(p.groups as string[]).slice(0, 4).join(" · ")}${(p.groups as string[]).length > 4 ? ` +${(p.groups as string[]).length - 4}个` : ""}`);
                                if (typeof p.max_groups === "number") parts.push(`最大分组: ${p.max_groups}`);
                              } else if (rn2 === 3) {
                                if (Array.isArray(p.open_events)) parts.push(`入场: ${(p.open_events as string[]).length}个事件`);
                                if (Array.isArray(p.exit_events)) parts.push(`出场: ${(p.exit_events as string[]).join(" · ")}`);
                                if (typeof p.max_open === "number") parts.push(`最大入场: ${p.max_open}`);
                                if (typeof p.max_exit === "number") parts.push(`最大出场: ${p.max_exit}`);
                              } else if (rn2 === 4) {
                                if (typeof p.decay_add === "number") parts.push(`Decay: +${p.decay_add}`);
                                if (typeof p.truncation_delta === "number") parts.push(`Truncation: ${p.truncation_delta > 0 ? "+" : ""}${p.truncation_delta}`);
                                if (Array.isArray(p.neutralizations)) parts.push(`中性化: ${(p.neutralizations as string[]).join(" · ")}`);
                                if (Array.isArray(p.wrappers)) parts.push(`Wrapper: ${(p.wrappers as string[]).length}种`);
                                if (typeof p.max_neutralizations === "number") parts.push(`最大中性化: ${p.max_neutralizations}`);
                              }
                              return <div style={{ color: "#777", marginTop: 2 }}>{parts.join("  |  ")}</div>;
                            })()}
                            {rn2 === 3 && Array.isArray(p.open_events) && (
                              <details style={{ marginTop: 2 }}>
                                <summary style={{ cursor: "pointer", color: "#888", fontSize: "0.9em" }}>展开入场事件</summary>
                                <div style={{ marginTop: 2, paddingLeft: 8 }}>
                                  {(p.open_events as string[]).map((ev: string, i: number) => <div key={i} style={{ fontFamily: "monospace", fontSize: "0.85em", color: "#666" }}>{i + 1}. {ev}</div>)}
                                </div>
                              </details>
                            )}
                          </div>
                        );
                      })}
                      <div style={{ color: "#888", fontSize: "0.85em" }}>
                        预计生成表达式数: {(() => {
                          let total = 0;
                          const rn2t = Number(roundNo);
                          strategyProfileIds.forEach(pid => {
                            const p = ((strategyProfiles.profiles || {}) as Record<string, JsonMap>)[pid];
                            if (!p) return;
                            if (rn2t === 2) total += (Array.isArray(p.group_ops) ? (p.group_ops as string[]).length : 3) * Math.min(Array.isArray(p.groups) ? (p.groups as string[]).length : 3, Number(p.max_groups) || 99);
                            else if (rn2t === 3) total += Math.min(Array.isArray(p.open_events) ? (p.open_events as string[]).length : 6, Number(p.max_open) || 99) * Math.min(Array.isArray(p.exit_events) ? (p.exit_events as string[]).length : 2, Number(p.max_exit) || 99);
                            else if (rn2t === 4) total += (Array.isArray(p.wrappers) ? (p.wrappers as string[]).length : 2) * Math.max(1, Math.min(Array.isArray(p.neutralizations) ? (p.neutralizations as string[]).length : 1, Number(p.max_neutralizations) || 99));
                          });
                          return `${total} 条/候选`;
                        })()}
                      </div>
                    </div>
                  )}
                </div>
                <label className="field"><span>选中候选ID</span>
                  <input value={selectedIds} onChange={(event) => setSelectedIds(event.target.value)} placeholder="从下方表格勾选" />
                </label>
                <div className="formRow">
                  <label className="field"><span>入队上限</span>
                    <NumInput value={roundQueueLimit} setValue={setRoundQueueLimit} />
                  </label>
                  <label className="field"><span>回测上限</span>
                    <NumInput value={roundRunLimit} setValue={setRoundRunLimit} />
                  </label>
                </div>
                <div className="actions">
                  {roundNo < 4 && (
                    <button onClick={() => run("晋级", () => {
                      const checked = Object.entries(checkedRows).filter(([, v]) => v).map(([k]) => Number(k));
                      const ids = checked.length > 0 ? checked : (selectedIds ? selectedIds.split(",").map(s => Number(s.trim())).filter(Boolean) : []);
                      return api.promoteRound(roundNo, { selected_ids: ids, strategy_options: strategyProfileIds.length ? { profile_ids: strategyProfileIds } : JSON.parse(strategyOptions || "{}") });
                    })}>{roundNo}.2 按策略生成新表达式</button>
                  )}
                  <button onClick={() => run("本轮入队", () => {
                    const checked = Object.entries(checkedRows).filter(([, v]) => v).map(([k]) => Number(k));
                    const ids = checked.length > 0 ? checked : (selectedIds ? selectedIds.split(",").map(s => Number(s.trim())).filter(Boolean) : []);
                    if (ids.length) return api.queueSelected({ selected_ids: ids, mode: "single" });
                    return api.queueRound(roundNo, { limit: roundQueueLimit, mode: "single" });
                  })}>{roundNo}.3 入队</button>
                  <button onClick={() => guardBacktest("本轮回测", () => api.runRoundBacktest(roundNo, { limit: roundRunLimit, dry_run: dryRun }).then(async (v) => (await refresh(), v)))}>{roundNo}.4 回测</button>
                </div>
              </section>
            </div>
            <section className="panel">
              <h3>筛选结果（勾选后可晋级/入队）</h3>
              {previewRows.length > 0 && (
                <div className="chips" style={{ marginBottom: 8 }}>
                  {(() => { const passCnt = previewRows.filter(r => r.pass_by_rule).length; return <><span>筛选命中: <b>{passCnt}</b></span><span>候选总数: <b>{previewRows.length}</b></span></>; })()}
                  <button onClick={() => { const suggested = previewRows.filter(r => r.suggested_keep).map(r => Number(r.candidate_id)); const map: Record<number, boolean> = {}; suggested.forEach(id => { map[id] = true; }); setCheckedRows(map); setSelectedIds(suggested.join(",")); }}>勾选推荐项</button>
                  <button onClick={() => { setCheckedRows({}); setSelectedIds(""); }}>清除勾选</button>
                </div>
              )}
              <DataTable
                rows={previewRows}
                sortable
                selectable
                selectedIds={(() => { const s = new Set<string|number>(); Object.entries(checkedRows).filter(([,v]) => v).forEach(([k]) => s.add(k)); return s; })()}
                onSelectionChange={(ids) => { const map: Record<number, boolean> = {}; ids.forEach(id => { map[Number(id)] = true; }); setCheckedRows(map); setSelectedIds(Array.from(ids).join(",")); }}
                rowIdKey="candidate_id"
                columns={[
                  { key: "candidate_id", label: "候选ID" },
                  { key: "template_id", label: "模板" },
                  { key: "sharpe", label: "Sharpe" },
                  { key: "fitness", label: "Fitness" },
                  { key: "turnover", label: "Turnover" },
                  { key: "margin", label: "Margin" },
                  { key: "score", label: "综合分" },
                  { key: "pass_by_rule", label: "条件通过", format: (v) => v ? "✓" : "" },
                  { key: "suggested_keep", label: "建议保留", format: (v) => v ? "✓" : "" },
                  { key: "candidate_status", label: "状态", format: (v) => statusZh[String(v??"")] || String(v??"") },
                  { key: "result_date", label: "日期" },
                  { key: "expression", label: "表达式", wide: true }
                ]}
                height={420}
              />
            </section>
            <section className="panel">
              <h3>轮次日志</h3>
              <DataTable
                rows={roundLogs}
                columns={[
                  { key: "run_id", label: "ID" },
                  { key: "round_no", label: "轮次" },
                  { key: "action", label: "动作", format: a },
                  { key: "created_at", label: "时间" },
                  { key: "result_json", label: "结果", wide: true }
                ]}
              />
            </section>
          </>
        )}

        {activeTab === "结果" && (
          <>
            <div style={{ fontSize: "0.85em", color: "#666", marginBottom: 12 }}>
              以下数据来自<b>本地 SQLite 数据库</b>中已完成的回测结果（BRAIN 真实 + 本地模拟）。默认只显示真实结果，勾选「包含模拟数据」可查看全部。
            </div>
            <section className="panel compact">
              <h3>阈值推进</h3>
              <div style={{ fontSize: "0.8em", color: "#888", marginBottom: 8 }}>
                扫描<b>本地 SQLite 数据库</b>中「来源状态」的候选，满足 Sharpe≥/Fitness≥/Turnover≤ 的自定义阈值即推进到「目标状态」。回测自动评分门槛是 1.25/1.0/0.7，这里可手动放宽（如 1.0/0.8/0.75）捞回接近达标的候选。
              </div>
              <div className="formRow small">
                <label className="field"><span>Sharpe ≥</span>
                  <NumInput step="0.05" value={thresholds.sharpe_min} setValue={(v) => setThresholds({ ...thresholds, sharpe_min: v })} />
                </label>
                <label className="field"><span>Fitness ≥</span>
                  <NumInput step="0.05" value={thresholds.fitness_min} setValue={(v) => setThresholds({ ...thresholds, fitness_min: v })} />
                </label>
                <label className="field"><span>Turnover ≤</span>
                  <NumInput step="0.05" value={thresholds.turnover_max} setValue={(v) => setThresholds({ ...thresholds, turnover_max: v })} />
                </label>
              </div>
              <div className="formRow small">
                <label className="field"><span>来源状态</span>
                  <select value={thresholds.source_status} onChange={(e) => setThresholds({ ...thresholds, source_status: e.target.value })}>
                    <option value="repair_needed">待修复</option>
                    <option value="queued">已入队</option>
                    <option value="check_failed">检查未通过</option>
                  </select>
                </label>
                <label className="field"><span>目标状态</span>
                  <select value={thresholds.target_status} onChange={(e) => setThresholds({ ...thresholds, target_status: e.target.value })}>
                    <option value="check_ready">待提交检查</option>
                    <option value="repair_needed">待修复</option>
                  </select>
                </label>
                <button onClick={() => run("阈值推进", () => api.applyThresholds({ ...thresholds, limit: 500 }).then(async (v) => (await refresh(), v)))}>
                  执行推进
                </button>
              </div>
            </section>
            <section className="panel compact">
              <h3>回测结果筛选</h3>
              <div className="formRow">
                <label className="field"><span>轮次</span>
                  <select value={resultRoundNo ?? ""} onChange={(e) => { const v = e.target.value; setResultRoundNo(v ? Number(v) : undefined); }}>
                    <option value="">全部轮次</option>
                    {[1, 2, 3, 4].map((n) => (<option key={n} value={n}>Round {n}</option>))}
                  </select>
                </label>
                <label className="field"><span>批次</span>
                  <select value={resultBatchId} onChange={(e) => setResultBatchId(e.target.value)}>
                    <option value="">全部批次</option>
                    {batches.map((b) => (<option key={b} value={b}>{b}</option>))}
                  </select>
                </label>
                <label className="toggle" style={{ marginTop: 4 }}>
                  <input type="checkbox" checked={includeDryRun} onChange={(e) => setIncludeDryRun(e.target.checked)} />
                  包含模拟数据
                </label>
                <button onClick={async () => { const rows = await api.results(500, resultRoundNo, resultBatchId, includeDryRun); setResults(rows || []); }}>
                  查询
                </button>
              </div>
            </section>
            {results.length > 0 && (
              <>
                <div style={{ fontSize: "0.8em", color: "#888", marginBottom: 4 }}>
                  基于当前筛选结果计算的平均值（非全库统计）：
                </div>
                <div className="metrics">
                  <Metric label="平均 Sharpe" value={Number((results.reduce((s, r) => s + asNumber(r.sharpe), 0) / results.filter(r => r.sharpe != null).length || 0).toFixed(3))} />
                  <Metric label="平均 Fitness" value={Number((results.reduce((s, r) => s + asNumber(r.fitness), 0) / results.filter(r => r.fitness != null).length || 0).toFixed(3))} />
                  <Metric label="平均 Turnover" value={Number((results.reduce((s, r) => s + asNumber(r.turnover), 0) / results.filter(r => r.turnover != null).length || 0).toFixed(3))} />
                </div>
              </>
            )}
            <section className="panel">
              <h3>回测结果</h3>
              <DataTable
                rows={results}
                columns={[
                  { key: "result_id", label: "结果ID" },
                  { key: "candidate_id", label: "候选ID" },
                  { key: "round_no", label: "轮次" },
                  { key: "brain_alpha_id", label: "平台ID" },
                  { key: "sharpe", label: "Sharpe" },
                  { key: "fitness", label: "Fitness" },
                  { key: "turnover", label: "Turnover" },
                  { key: "candidate_status", label: "候选状态", format: s },
                  { key: "result_created_at", label: "回测时间" }
                ]}
              />
            </section>
          </>
        )}

        {activeTab === "候选" && (
          <section className="panel">
            <h3>候选浏览</h3>
            <div className="formRow">
              <select value={candidateStatus} onChange={(event) => setCandidateStatus(event.target.value)}>
                {statuses.map((status) => (
                  <option key={status} value={status}>{statusZh[status] || status}</option>
                ))}
              </select>
              <select value={batchId} onChange={(event) => setBatchId(event.target.value)}>
                <option value="">全部批次</option>
                {batches.map((batch) => (
                  <option key={batch}>{batch}</option>
                ))}
              </select>
              <button onClick={loadCandidates}>读取候选</button>
              <button
                onClick={() =>
                  run("候选入队", () =>
                    api.queueGenerated({ batch_id: batchId, limit: 120, mode: "single" }).then(async (v) => (await refresh(), v))
                  )
                }
              >
                入队当前条件
              </button>
              <button onClick={() => guardBacktest("队列回测", () => api.runBacktestBatch({ limit: 50, dry_run: dryRun }).then(async (v) => (await refresh(), v)))}>
                执行队列回测
              </button>
            </div>
            <DataTable
              rows={candidates}
              columns={[
                { key: "candidate_id", label: "候选ID" },
                { key: "batch_id", label: "批次" },
                { key: "round_no", label: "轮次" },
                { key: "template_id", label: "模板" },
                { key: "status", label: "状态", format: s },
                { key: "reject_reason", label: "原因", format: r },
                { key: "expression", label: "表达式", wide: true }
              ]}
            />
          </section>
        )}

        {activeTab === "修复" && (
          <>
            <section className="panel compact">
              <h3>构建修复队列</h3>
              <div style={{ fontSize: "0.8em", color: "#888", marginBottom: 8 }}>
                回测自动评分后不达标的候选会标记为「待修复」。构建修复队列会根据换手率/夏普/适应度自动分类原因并建议修复动作。
              </div>
              <div className="formRow">
                <label className="field"><span>构建上限</span>
                  <NumInput value={repairLimit} setValue={setRepairLimit} />
                </label>
                <button onClick={() => run("构建修复队列", () => api.buildRepair({ limit: repairLimit }).then(async (v) => { if (v && typeof v === "object") setRepairStats(v as JsonMap); return v; }).then(async (v) => (await refresh(), v)))}>
                  构建修复队列
                </button>
                <button className="primary" onClick={() => run("一键修复并排队", () => api.autoFixRepair(repairLimit).then(async (v) => { await refresh(); const rows = await api.getQueue("", "", 2000); setQueueRows(rows || []); return v; }))}>
                  一键修复并排队
                </button>
              </div>
              <div style={{ fontSize: "0.8em", color: "#888", marginTop: 4 }}>
                一键修复会按每个候选的诊断原因自动调整参数（decay/窗口/truncation），生成新变体并自动入队到回测队列。
              </div>
              {Object.keys(repairStats).length > 0 && (
                <div className="chips">
                  {Object.entries(repairStats).filter(([k]) => k !== "reason_stats").map(([k, v]) => (
                    <span key={k}>{k}: <b>{text(v)}</b></span>
                  ))}
                  {!!(repairStats.reason_stats) && typeof repairStats.reason_stats === "object" && (
                    <span>原因分布: {JSON.stringify(repairStats.reason_stats)}</span>
                  )}
                </div>
              )}
            </section>
            <section className="panel">
              <h3>修复队列</h3>
              <DataTable
                rows={repairRows}
                columns={[
                  { key: "repair_id", label: "修复ID" },
                  { key: "candidate_id", label: "候选ID" },
                  { key: "reason", label: "原因", format: r },
                  { key: "status", label: "状态", format: s },
                  { key: "action_plan_json", label: "动作", full: true }
                ]}
              />
            </section>
          </>
        )}

        {activeTab === "提交" && (
          <>
            <section className="panel compact">
              <h3>提交检查</h3>
              <div style={{ fontSize: "0.8em", color: "#888", marginBottom: 8 }}>
                对「待提交检查」状态的候选执行 BRAIN 自相关/生产相关性检查，通过的变为「已通过检查」。
              </div>
              <div className="formRow">
                <label className="field"><span>检查上限</span>
                  <NumInput value={checkLimit} setValue={setCheckLimit} />
                </label>
                <button onClick={() => guardBacktest("提交检查", () => api.runSubmissionChecks({ limit: checkLimit, dry_run: dryRun }).then(async (v) => (await refresh(), v)))}>
                  执行提交检查
                </button>
              </div>
            </section>
            <div style={{ display: "grid", gridTemplateColumns: "minmax(320px, 1fr) minmax(0, 3fr)", gap: 14, marginBottom: 14 }}>
              <section className="panel">
                <h3>检查结果</h3>
                <DataTable
                  rows={checks}
                  columns={[
                    { key: "candidate_id", label: "候选ID" },
                    { key: "check_status", label: "状态", format: s },
                    { key: "self_correlation", label: "自相关" },
                    { key: "production_correlation", label: "生产相关" }
                  ]}
                />
              </section>
              <section className="panel">
                <h3>优先榜</h3>
                <div style={{ fontSize: "0.8em", color: "#888", marginBottom: 8 }}>
                  综合得分排名：1.8×Sharpe + 1.2×Fitness + 25×Margin - 相关性惩罚 - 换手惩罚。分数≥3.5 且检查通过的建议提交。
                </div>
                <DataTable
                  rows={ranking}
                  columns={[
                    { key: "candidate_id", label: "候选ID" },
                    { key: "score", label: "综合分" },
                    { key: "recommended_action", label: "推荐动作", format: (v) => ({ submit: "建议提交", watch: "建议观察", repair: "建议修复", check: "等待检查" }[String(v ?? "")] || String(v ?? "")) },
                    { key: "check_status", label: "检查状态", format: s },
                    { key: "sharpe", label: "Sharpe" },
                    { key: "fitness", label: "Fitness" },
                    { key: "turnover", label: "Turnover" },
                    { key: "margin", label: "Margin" },
                    { key: "self_correlation", label: "自相关" },
                    { key: "production_correlation", label: "生产相关" }
                  ]}
                />
              </section>
            </div>
          </>
        )}

        {activeTab === "监控" && (
          <>
            <section className="panel">
              <h3>队列管理</h3>
              <div style={{ fontSize: "0.82em", color: "#888", marginBottom: 8 }}>
                展示所有排队中和运行中的候选。序号越小优先级越高（可置顶调整）。回测完成后自动移出列表。候选需先通过「轮次」Tab 的入队操作进入队列。
              </div>
              <div className="formRow small" style={{ marginBottom: 8 }}>
                <label className="field"><span>状态</span>
                  <select value={queueStatus} onChange={(e) => setQueueStatus(e.target.value)}>
                    <option value="">全部</option>
                    <option value="queued">排队中</option>
                    <option value="running">运行中</option>
                  </select>
                </label>
                <label className="field"><span>批次</span>
                  <select value={batchId} onChange={(e) => setBatchId(e.target.value)}>
                    <option value="">全部批次</option>
                    {batches.map((b) => (<option key={b} value={b}>{b}</option>))}
                  </select>
                </label>
                <button onClick={async () => { const rows = await api.getQueue(queueStatus, batchId, 2000); setQueueRows(rows || []); setQueueCheckedRows(new Set()); }}>
                  刷新队列
                </button>
                {(() => { const checked = [...queueCheckedRows].map(Number).filter(Boolean); return checked.length > 0 && (<>
                  <button onClick={() => run("置顶", () => api.bumpQueue(checked).then(async (v) => { const rows = await api.getQueue(queueStatus, batchId, 2000); setQueueRows(rows || []); setQueueCheckedRows(new Set()); await refresh(); return v; }))}>
                    ⬆ 置顶
                  </button>
                  <button onClick={() => guardBacktest("继续回测", () => api.runBacktestBatch({ limit: checked.length, dry_run: dryRun }).then(async (v) => { await refresh(); const rows = await api.getQueue(queueStatus, batchId, 2000); setQueueRows(rows || []); setQueueCheckedRows(new Set()); return v; }))}>
                    继续回测 ({checked.length}个)
                  </button>
                </>); })()}
              </div>
              <DataTable
                rows={queueRows}
                sortable
                selectable
                selectedIds={queueCheckedRows}
                onSelectionChange={setQueueCheckedRows}
                rowIdKey="candidate_id"
                height={360}
                columns={[
                  { key: "position", label: "序号" },
                  { key: "candidate_id", label: "候选ID" },
                  { key: "round_no", label: "轮次" },
                  { key: "batch_id", label: "批次" },
                  { key: "status", label: "状态", format: s },
                  { key: "queue_priority", label: "优先级" },
                  { key: "expression", label: "表达式", wide: true },
                  { key: "created_at", label: "入队时间" }
                ]}
              />
            </section>
            <div className="formRow" style={{ marginBottom: 12 }}>
              <label className="toggle" style={{ alignItems: "center", whiteSpace: "normal" }}>
                <input type="checkbox" checked={autoRefresh} onChange={(e) => setAutoRefresh(e.target.checked)} style={{ flexShrink: 0 }} />
                自动刷新（每隔N秒自动拉取最新数据，适合回测运行时观察进度）
              </label>
              {autoRefresh && (
                <label className="field" style={{ flex: "0 0 auto", marginBottom: 0 }}>
                  <span>间隔(秒)</span>
                  <NumInput value={refreshInterval} setValue={setRefreshInterval} style={{ width: 80 }} />
                </label>
              )}
              <button onClick={() => run("手动刷新", refresh, { quiet: true })}>手动刷新</button>
            </div>
            <div className="grid two">
            <section className="panel">
              <h3>任务</h3>
              <div style={{ fontSize: "0.8em", color: "#888", marginBottom: 6 }}>
                回测任务记录。每个任务对应一批入队候选，status=completed 表示已完成。
              </div>
              <DataTable
                rows={jobs}
                columns={[
                  { key: "job_id", label: "任务ID" },
                  { key: "mode", label: "模式" },
                  { key: "status", label: "状态", format: s },
                  { key: "created_at", label: "创建时间" },
                  { key: "error_message", label: "错误", wide: true }
                ]}
              />
            </section>
            <section className="panel">
              <h3>错误流</h3>
              <div style={{ fontSize: "0.8em", color: "#888", marginBottom: 6 }}>
                回测或校验失败的候选记录，含失败原因。排查问题时可从这里找线索。
              </div>
              <DataTable
                rows={errors}
                columns={[
                  { key: "candidate_id", label: "候选ID" },
                  { key: "status", label: "状态", format: s },
                  { key: "reject_reason", label: "原因", format: r, full: true },
                  { key: "updated_at", label: "时间" }
                ]}
              />
            </section>
          </div>
          </>
        )}

        {activeTab === "系统" && (
          <div className="grid two">
            <section className="panel">
              <h3>BRAIN 会话</h3>
              <div style={{ fontSize: "0.8em", color: "#888", marginBottom: 8 }}>
                登录 WorldQuant BRAIN 平台。密码仅存进程内存，不落库。实时回测和提交检查需要先登录。
              </div>
              <label className="field">
                <span>用户名</span>
                <input value={brainForm.username} onChange={(event) => setBrainForm({ ...brainForm, username: event.target.value })} />
              </label>
              <label className="field">
                <span>密码</span>
                <input type="password" value={brainForm.password} onChange={(event) => setBrainForm({ ...brainForm, password: event.target.value })} />
              </label>
              <label className="toggle">
                <input type="checkbox" checked={brainForm.verify_ssl} onChange={(event) => setBrainForm({ ...brainForm, verify_ssl: event.target.checked })} />
                SSL 校验
              </label>
              <div className="actions">
                <button className="primary" onClick={() => run("BRAIN 登录", () => api.brainLogin(brainForm).then(async (v) => (await refresh(), v)))}>登录</button>
                <button onClick={() => run("BRAIN 登出", () => api.brainLogout().then(async (v) => (await refresh(), v)))}>登出</button>
              </div>
            </section>
            <section className="panel">
              <h3>报告</h3>
              <div style={{ fontSize: "0.8em", color: "#888", marginBottom: 8 }}>
                基于当前数据库快照生成 Markdown 格式的融合报告（含指标统计/提交排名/修复建议）。
              </div>
              <button className="primary" onClick={() => run("生成报告", () => api.generateReport())}>生成 Markdown 报告</button>
              <button style={{ marginLeft: 8 }} onClick={async () => { const files = await api.listReports(); setReportFiles(files || []); }}>
                加载报告列表
              </button>
              {reportFiles.length > 0 && (
                <div style={{ marginTop: 8, maxHeight: 200, overflow: "auto" }}>
                  {reportFiles.map((f) => (
                    <div key={text(f.file)} style={{ padding: "4px 0", borderBottom: "1px solid #eee", fontSize: "0.85em", display: "flex", justifyContent: "space-between" }}>
                      <span>{text(f.file)}</span>
                      <span style={{ color: "#999" }}>{asNumber(f.size)} B</span>
                    </div>
                  ))}
                </div>
              )}
            </section>
            <section className="panel">
              <h3>模板目录</h3>
              {templates.length > 0 ? (
                <DataTable rows={templates} height={200}
                  columns={[
                    { key: "template_id", label: "模板ID", wide: true },
                    { key: "template_version", label: "版本" },
                    { key: "pattern_id", label: "模式" },
                    { key: "category", label: "分类" }
                  ]}
                />
              ) : <div style={{ color: "#999" }}>暂无模板，请点击下方「导入模板」</div>}
            </section>
            <section className="panel">
              <h3>系统维护</h3>
              <div style={{ fontSize: "0.82em", color: "#888", marginBottom: 4 }}>
                导入模板到数据库，或从 wiki 同步数据集注册表。
              </div>
              <div className="actions">
                <button onClick={() => run("导入模板", () => api.importTemplates().then(async (v) => (await refresh(), v)))}>
                  导入模板
                </button>
                <button onClick={() => run("同步注册表", () => api.syncRegistry().then(async (v) => (await refresh(), v)))}>
                  从 Wiki 同步注册表
                </button>
                <button style={{ background: "#fff3f3", borderColor: "#f2b8b5", color: "#b42318" }} onClick={() => {
                  if (!window.confirm("确定重启后端？仅当 uvicorn 使用 --reload 启动时生效。")) return;
                  run("重启后端", () => api.restartBackend());
                }}>
                  重启后端
                </button>
              </div>
              <div style={{ fontSize: "0.78em", color: "#999", marginTop: 4 }}>
                通过 touch 文件触发 uvicorn --reload 热重载。仅在 uvicorn 加 --reload 参数启动时生效，否则无操作。不影响正在进行的回测。
              </div>
            </section>
          </div>
        )}

      </section>
    </main>
  );
}
