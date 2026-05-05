export type JsonMap = Record<string, unknown>;

export class ApiError extends Error {
  status: number;
  details: unknown;

  constructor(message: string, status: number, details?: unknown) {
    super(message);
    this.status = status;
    this.details = details;
  }
}

export const DEFAULT_API_BASE = process.env.NEXT_PUBLIC_API_BASE_URL || "http://127.0.0.1:8001";

async function request<T>(baseUrl: string, path: string, init?: RequestInit): Promise<T> {
  let response: Response;
  try {
    response = await fetch(`${baseUrl.replace(/\/$/, "")}${path}`, {
      ...init,
      headers: {
        "Content-Type": "application/json",
        ...(init?.headers || {})
      }
    });
  } catch (error) {
    throw new ApiError(`FastAPI 不可用：${error instanceof Error ? error.message : String(error)}`, 0);
  }

  const text = await response.text();
  const body = text ? JSON.parse(text) : null;
  if (!response.ok) {
    const detail = body?.detail || body || {};
    const message = detail?.message || `FastAPI 返回错误 ${response.status}`;
    throw new ApiError(message, response.status, detail);
  }
  return body as T;
}

const qs = (params: Record<string, string | number | boolean | undefined>) => {
  const search = new URLSearchParams();
  Object.entries(params).forEach(([key, value]) => {
    if (value !== undefined && value !== "") search.set(key, String(value));
  });
  const query = search.toString();
  return query ? `?${query}` : "";
};

export function createApi(baseUrl: string) {
  const get = <T>(path: string) => request<T>(baseUrl, path);
  const post = <T>(path: string, payload?: JsonMap) =>
    request<T>(baseUrl, path, { method: "POST", body: JSON.stringify(payload || {}) });

  return {
    health: () => get<JsonMap>("/health"),
    brainStatus: () => get<{ ready: boolean; message: string }>("/auth/brain/status"),
    brainLogin: (payload: { username: string; password: string; verify_ssl: boolean }) =>
      post<{ ready: boolean; message: string }>("/auth/brain/login", payload),
    brainLogout: () => post<{ ready: boolean; message: string }>("/auth/brain/logout"),
    overview: () => get<JsonMap>("/dashboard/overview"),
    templates: () => get<JsonMap[]>("/templates"),
    datasets: () => get<{ count: number; datasets: JsonMap[] }>("/datasets"),
    brainDatasets: (region: string, universe: string, delay: number) =>
      get<{ payload: unknown }>(`/generation/brain/datasets${qs({ region, universe, delay })}`),
    brainDatafields: (datasetId: string, region: string, universe: string, delay: number, maxRecords = 500) =>
      get<{ fields: JsonMap[]; total: number }>(`/generation/brain/datafields${qs({ dataset_id: datasetId, region, universe, delay, max_records: maxRecords })}`),
    batches: (limit = 30) => get<{ batches: string[] }>(`/batches${qs({ limit })}`),
    results: (limit = 200, roundNo?: number, batchId = "", includeDryRun = false) =>
      get<JsonMap[]>(`/results/recent${qs({ limit, round_no: roundNo, batch_id: batchId, include_dry_run: includeDryRun })}`),
    candidates: (status: string, batchId = "", limit = 200) =>
      get<JsonMap[]>(`/candidates${qs({ status, batch_id: batchId, limit })}`),
    jobs: (limit = 100) => get<{ simulation_jobs: JsonMap[]; round_runs: JsonMap[] }>(`/dashboard/jobs${qs({ limit })}`),
    errors: (limit = 50) => get<{ errors: JsonMap[] }>(`/dashboard/recent-errors${qs({ limit })}`),
    repairQueue: (limit = 200) => get<JsonMap[]>(`/repair/queue${qs({ limit })}`),
    submissionChecks: (limit = 200) => get<JsonMap[]>(`/submission/checks${qs({ limit })}`),
    submissionRanking: (limit = 200) => get<JsonMap[]>(`/submission/ranking${qs({ limit })}`),
    roundLogs: (limit = 200) => get<JsonMap[]>(`/rounds/logs${qs({ limit })}`),
    strategyProfiles: (roundNo: number) => get<JsonMap>(`/rounds/${roundNo}/strategy-profiles`),
    generateTemplate: (templateId: string, maxCandidates: number) =>
      post<JsonMap>(`/generation/templates/${encodeURIComponent(templateId)}/candidates`, { max_candidates: maxCandidates }),
    generateDataset: (datasetId: string, payload: JsonMap) =>
      post<JsonMap>(`/generation/datasets/${encodeURIComponent(datasetId)}/candidates`, payload),
    generateDatasetApi: (datasetId: string, payload: JsonMap) =>
      post<JsonMap>(`/generation/datasets/${encodeURIComponent(datasetId)}/api-candidates`, payload),
    generateDatasetApiTemplate: (datasetId: string, payload: JsonMap) =>
      post<JsonMap>(`/generation/datasets/${encodeURIComponent(datasetId)}/api-template-candidates`, payload),
    stage1Prefilter: (payload: JsonMap) => post<JsonMap>("/rounds/stage1/prefilter", payload),
    stage1Prune: (payload: JsonMap) => post<JsonMap>("/rounds/stage1/prune", payload),
    stage1Backtest: (payload: JsonMap) => post<JsonMap>("/rounds/stage1/backtest", payload),
    queueGenerated: (payload: JsonMap) => post<JsonMap>("/rounds/queue/generated", payload),
    queueSelected: (payload: JsonMap) => post<JsonMap>("/rounds/queue/selected", payload),
    runBacktestBatch: (payload: JsonMap) => post<JsonMap>("/rounds/backtest", payload),
    previewRound: (roundNo: number, payload: JsonMap) => post<JsonMap[]>(`/rounds/${roundNo}/filter/preview`, payload),
    legacyRound: (roundNo: number, payload: JsonMap) => post<JsonMap>(`/rounds/${roundNo}/filter/legacy`, payload),
    promoteRound: (roundNo: number, payload: JsonMap) => post<JsonMap>(`/rounds/${roundNo}/promote`, payload),
    queueRound: (roundNo: number, payload: JsonMap) => post<JsonMap>(`/rounds/${roundNo}/queue`, payload),
    runRoundBacktest: (roundNo: number, payload: JsonMap) => post<JsonMap>(`/rounds/${roundNo}/backtest`, payload),
    applyThresholds: (payload: JsonMap) => post<JsonMap>("/results/thresholds", payload),
    buildRepair: (payload: JsonMap) => post<JsonMap>("/repair/build", payload),
    autoFixRepair: (limit = 50) => post<JsonMap>(`/repair/auto-fix?limit=${limit}`),
    runSubmissionChecks: (payload: JsonMap) => post<JsonMap>("/submission/checks/run", payload),
    generateReport: () => post<{ path: string }>("/reports/generate"),
    listReports: () => get<JsonMap[]>("/reports/list"),
    importTemplates: () => post<{ imported: number; template_ids: string[]; source: string }>("/system/import-templates"),
    syncRegistry: () => post<{ synced: boolean; source: string; dest: string }>("/system/sync-registry"),
    restartBackend: () => post<{ restarted: boolean; message: string }>("/system/restart"),
    getQueue: (status = "", batchId = "", limit = 500) => get<JsonMap[]>(`/queue${qs({ status, batch_id: batchId, limit })}`),
    bumpQueue: (candidateIds: number[]) => post<{ updated: number; candidate_ids: number[] }>("/queue/bump", { candidate_ids: candidateIds })
  };
}

export function asNumber(value: unknown, fallback = 0): number {
  const parsed = Number(value);
  return Number.isFinite(parsed) ? parsed : fallback;
}

export function text(value: unknown): string {
  if (value === null || value === undefined) return "";
  if (typeof value === "object") return JSON.stringify(value);
  return String(value);
}
