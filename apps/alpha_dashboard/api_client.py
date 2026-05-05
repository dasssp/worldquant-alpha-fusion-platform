from __future__ import annotations

from typing import Any, Dict, List

import requests


class AlphaFusionAPIError(RuntimeError):
    pass


class AlphaFusionAPIClient:
    def __init__(self, base_url: str = "http://127.0.0.1:8001", timeout: float = 10.0) -> None:
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout

    def _get(self, path: str, params: Dict[str, Any] | None = None) -> Any:
        url = f"{self.base_url}{path}"
        try:
            resp = requests.get(url, params=params or {}, timeout=self.timeout)
        except requests.RequestException as exc:
            raise AlphaFusionAPIError(f"FastAPI 不可用：{exc}") from exc
        if resp.status_code >= 400:
            try:
                detail = resp.json().get("detail", {})
            except ValueError:
                detail = resp.text
            raise AlphaFusionAPIError(f"FastAPI 返回错误 {resp.status_code}: {detail}")
        return resp.json()

    def _post(self, path: str, payload: Dict[str, Any] | None = None) -> Any:
        url = f"{self.base_url}{path}"
        try:
            resp = requests.post(url, json=payload or {}, timeout=self.timeout)
        except requests.RequestException as exc:
            raise AlphaFusionAPIError(f"FastAPI 不可用：{exc}") from exc
        if resp.status_code >= 400:
            try:
                detail = resp.json().get("detail", {})
            except ValueError:
                detail = resp.text
            raise AlphaFusionAPIError(f"FastAPI 返回错误 {resp.status_code}: {detail}")
        return resp.json()

    def get_summary(self) -> Dict[str, int]:
        return self._get("/summary")

    def get_brain_status(self) -> Dict[str, Any]:
        return self._get("/auth/brain/status")

    def brain_login(self, username: str, password: str, verify_ssl: bool = True) -> Dict[str, Any]:
        return self._post(
            "/auth/brain/login",
            {"username": username, "password": password, "verify_ssl": verify_ssl},
        )

    def brain_logout(self) -> Dict[str, Any]:
        return self._post("/auth/brain/logout")

    def get_templates(self) -> List[Dict[str, Any]]:
        return self._get("/templates")

    def get_datasets(self) -> Dict[str, Any]:
        return self._get("/datasets")

    def get_brain_datasets(self, region: str, universe: str, delay: int) -> Any:
        return self._get(
            "/generation/brain/datasets",
            params={"region": region, "universe": universe, "delay": delay},
        ).get("payload", {})

    def get_batches(self, limit: int = 30) -> List[str]:
        return self._get("/batches", params={"limit": limit}).get("batches", [])

    def get_candidates(self, status: str, batch_id: str = "", limit: int = 500) -> List[Dict[str, Any]]:
        return self._get("/candidates", params={"status": status, "batch_id": batch_id, "limit": limit})

    def get_dashboard_overview(self) -> Dict[str, Any]:
        return self._get("/dashboard/overview")

    def get_dashboard_jobs(self, limit: int = 100) -> Dict[str, Any]:
        return self._get("/dashboard/jobs", params={"limit": limit})

    def get_recent_errors(self, limit: int = 50) -> List[Dict[str, Any]]:
        return self._get("/dashboard/recent-errors", params={"limit": limit}).get("errors", [])

    def get_results_recent(self, limit: int = 500) -> List[Dict[str, Any]]:
        return self._get("/results/recent", params={"limit": limit})

    def get_repair_queue(self, limit: int = 500) -> List[Dict[str, Any]]:
        return self._get("/repair/queue", params={"limit": limit})

    def get_round_logs(self, limit: int = 200) -> List[Dict[str, Any]]:
        return self._get("/rounds/logs", params={"limit": limit})

    def get_submission_checks(self, limit: int = 500) -> List[Dict[str, Any]]:
        return self._get("/submission/checks", params={"limit": limit})

    def get_submission_ranking(self, limit: int = 300) -> List[Dict[str, Any]]:
        return self._get("/submission/ranking", params={"limit": limit})

    def get_strategy_profiles(self, round_no: int) -> Dict[str, Any]:
        return self._get(f"/rounds/{round_no}/strategy-profiles")

    def generate_template_candidates(self, template_id: str, max_candidates: int) -> Dict[str, Any]:
        return self._post(f"/generation/templates/{template_id}/candidates", {"max_candidates": max_candidates})

    def generate_dataset_candidates(
        self,
        dataset_id: str,
        max_fields: int,
        basic_ops: List[str],
        ts_ops: List[str],
        windows: List[int],
        max_candidates: int,
        settings: Dict[str, Any],
    ) -> Dict[str, Any]:
        return self._post(
            f"/generation/datasets/{dataset_id}/candidates",
            {
                "max_fields": max_fields,
                "basic_ops": basic_ops,
                "ts_ops": ts_ops,
                "windows": windows,
                "max_candidates": max_candidates,
                "settings": settings,
            },
        )

    def generate_dataset_api_candidates(
        self,
        dataset_id: str,
        max_fields: int,
        basic_ops: List[str],
        ts_ops: List[str],
        windows: List[int],
        max_candidates: int,
        settings: Dict[str, Any],
        max_api_records: int = 500,
    ) -> Dict[str, Any]:
        return self._post(
            f"/generation/datasets/{dataset_id}/api-candidates",
            {
                "max_fields": max_fields,
                "basic_ops": basic_ops,
                "ts_ops": ts_ops,
                "windows": windows,
                "max_candidates": max_candidates,
                "settings": settings,
                "max_api_records": max_api_records,
            },
        )

    def generate_dataset_api_template_candidates(
        self,
        dataset_id: str,
        template_id: str,
        max_fields: int,
        max_candidates: int,
        settings: Dict[str, Any],
        max_api_records: int = 500,
    ) -> Dict[str, Any]:
        return self._post(
            f"/generation/datasets/{dataset_id}/api-template-candidates",
            {
                "template_id": template_id,
                "max_fields": max_fields,
                "max_candidates": max_candidates,
                "settings": settings,
                "max_api_records": max_api_records,
            },
        )

    def stage1_prefilter(
        self,
        batch_id: str,
        scan_limit: int,
        allowed_operators: List[str],
        allowed_windows: List[int],
    ) -> Dict[str, Any]:
        return self._post(
            "/rounds/stage1/prefilter",
            {
                "batch_id": batch_id,
                "scan_limit": scan_limit,
                "allowed_operators": allowed_operators,
                "allowed_windows": allowed_windows,
            },
        )

    def stage1_prune(self, batch_id: str, keep_per_field: int, scan_limit: int) -> Dict[str, Any]:
        return self._post(
            "/rounds/stage1/prune",
            {"batch_id": batch_id, "keep_per_field": keep_per_field, "scan_limit": scan_limit},
        )

    def stage1_backtest(self, batch_id: str, limit: int, dry_run: bool) -> Dict[str, Any]:
        return self._post("/rounds/stage1/backtest", {"batch_id": batch_id, "limit": limit, "dry_run": dry_run})

    def queue_generated(self, limit: int, batch_id: str = "", mode: str = "single") -> Dict[str, Any]:
        return self._post("/rounds/queue/generated", {"batch_id": batch_id, "limit": limit, "mode": mode})

    def queue_selected(self, selected_ids: List[int], mode: str = "single") -> Dict[str, Any]:
        return self._post("/rounds/queue/selected", {"selected_ids": selected_ids, "mode": mode})

    def queue_round(self, round_no: int, limit: int, mode: str = "single") -> Dict[str, Any]:
        return self._post(f"/rounds/{round_no}/queue", {"limit": limit, "mode": mode})

    def run_backtest_batch(self, limit: int, dry_run: bool) -> Dict[str, Any]:
        return self._post("/rounds/backtest", {"limit": limit, "dry_run": dry_run})

    def run_round_backtest(self, round_no: int, limit: int, dry_run: bool) -> Dict[str, Any]:
        return self._post(f"/rounds/{round_no}/backtest", {"limit": limit, "dry_run": dry_run})

    def preview_round_filter(self, round_no: int, payload: Dict[str, Any]) -> List[Dict[str, Any]]:
        return self._post(f"/rounds/{round_no}/filter/preview", payload)

    def legacy_round_filter(self, round_no: int, payload: Dict[str, Any]) -> Dict[str, Any]:
        return self._post(f"/rounds/{round_no}/filter/legacy", payload)

    def promote_round(self, round_no: int, selected_ids: List[int], strategy_options: Dict[str, Any]) -> Dict[str, Any]:
        return self._post(
            f"/rounds/{round_no}/promote",
            {"selected_ids": selected_ids, "strategy_options": strategy_options},
        )

    def apply_result_thresholds(
        self,
        sharpe_min: float,
        fitness_min: float,
        turnover_max: float,
        source_status: str,
        target_status: str,
        limit: int,
    ) -> Dict[str, Any]:
        return self._post(
            "/results/thresholds",
            {
                "sharpe_min": sharpe_min,
                "fitness_min": fitness_min,
                "turnover_max": turnover_max,
                "source_status": source_status,
                "target_status": target_status,
                "limit": limit,
            },
        )

    def build_repair_queue(self, limit: int) -> Dict[str, Any]:
        return self._post("/repair/build", {"limit": limit})

    def run_submission_checks(self, limit: int, dry_run: bool) -> Dict[str, Any]:
        return self._post("/submission/checks/run", {"limit": limit, "dry_run": dry_run})

    def generate_report(self) -> Dict[str, str]:
        return self._post("/reports/generate")
