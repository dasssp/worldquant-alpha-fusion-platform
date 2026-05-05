from __future__ import annotations

import random
from dataclasses import dataclass
from time import sleep
from typing import Any, Dict, List, Optional

import requests


@dataclass
class BrainCredentials:
    username: str
    password: str
    verify_ssl: bool = True


class BrainAPIClient:
    def __init__(self, credentials: Optional[BrainCredentials] = None) -> None:
        self.credentials = credentials
        self.session: Optional[requests.Session] = None

    def login(self) -> bool:
        if not self.credentials:
            return False
        s = requests.Session()
        s.auth = (self.credentials.username, self.credentials.password)
        s.verify = self.credentials.verify_ssl
        resp = s.post("https://api.worldquantbrain.com/authentication", timeout=30)
        if resp.status_code == 401:
            return False
        self.session = s
        return True

    def is_ready(self) -> bool:
        return self.session is not None

    def fetch_datasets(
        self,
        region: str = "USA",
        universe: str = "TOP3000",
        delay: int = 1,
        instrument_type: str = "EQUITY",
    ) -> Dict[str, Any]:
        if not self.session:
            raise RuntimeError("session not initialized")
        url = (
            "https://api.worldquantbrain.com/data-sets?"
            f"instrumentType={instrument_type}&region={region}&delay={delay}&universe={universe}"
        )
        return self.session.get(url, timeout=30).json()

    def fetch_datafields(
        self,
        dataset_id: str,
        region: str = "USA",
        universe: str = "TOP3000",
        delay: int = 1,
        instrument_type: str = "EQUITY",
        limit: int = 50,
        search: str = "",
        max_records: int = 500,
    ) -> List[Dict[str, Any]]:
        if not self.session:
            raise RuntimeError("session not initialized")

        def _request_json(url: str) -> Dict[str, Any]:
            """Single request with rate-limit retry for 429 responses."""
            for attempt in range(3):
                resp = self.session.get(url, timeout=30)
                if resp.status_code in (401, 403):
                    raise RuntimeError("BRAIN 会话已失效，请重新登录后再生成。")
                if resp.status_code == 429:
                    retry_after = resp.headers.get("Retry-After", "2")
                    try:
                        wait = float(retry_after)
                    except ValueError:
                        wait = 2.0
                    if attempt < 2:
                        sleep(wait)
                        continue
                    raise RuntimeError("BRAIN 数据字段接口请求过于频繁 (429)，重试后仍失败。")
                if resp.status_code >= 400:
                    raise RuntimeError(f"BRAIN 数据字段接口异常: HTTP {resp.status_code}")
                data = resp.json()
                if not isinstance(data, dict):
                    raise RuntimeError("BRAIN 数据字段接口返回格式异常（非 JSON 对象）。")
                if isinstance(data.get("detail"), str) and data.get("detail"):
                    raise RuntimeError(f"BRAIN 数据字段接口返回: {data.get('detail')}")
                return data
            raise RuntimeError("BRAIN 数据字段接口请求过于频繁 (429)，重试后仍失败。")

        if search:
            base_url = (
                "https://api.worldquantbrain.com/data-fields?"
                f"instrumentType={instrument_type}&region={region}&delay={delay}&universe={universe}"
                f"&search={search}&limit={limit}&offset={{offset}}"
            )
            total = min(max_records, 200)
        else:
            base_url = (
                "https://api.worldquantbrain.com/data-fields?"
                f"instrumentType={instrument_type}&region={region}&delay={delay}&universe={universe}"
                f"&dataset.id={dataset_id}&limit={limit}&offset={{offset}}"
            )
            probe = _request_json(base_url.format(offset=0))
            probe_results = probe.get("results", [])
            if not isinstance(probe_results, list):
                probe_results = []
            count_val = int(probe.get("count", 0) or 0)
            if count_val > 0:
                total = min(max_records, count_val)
            else:
                total = min(max_records, len(probe_results))

        out: List[Dict[str, Any]] = []
        # Ensure at least first page is parsed when total is unknown/zero-like.
        offsets = list(range(0, total, limit)) if total > 0 else [0]
        for i, offset in enumerate(offsets):
            # Add a 0.8s pause between paginated requests to stay within BRAIN rate limits.
            # Skip the delay for the very first offset when it equals 0 (already fetched by probe).
            if i > 0 or offset != 0 or (offsets[0] != 0):
                sleep(0.8)
            data = _request_json(base_url.format(offset=offset))
            results = data.get("results", [])
            if not isinstance(results, list):
                continue
            for item in results:
                if isinstance(item, dict):
                    out.append(item)
                elif isinstance(item, str) and item.strip():
                    out.append({"id": item.strip(), "type": "MATRIX"})
            if len(out) >= max_records:
                break
        if not out:
            raise RuntimeError("未获取到任何数据字段（dataset 为空、无权限或筛选条件不匹配）。")
        return out[:max_records]

    def submit_simulation(self, expression: str, settings: Dict[str, Any], dry_run: bool = True) -> Dict[str, Any]:
        """
        In dry_run mode we return deterministic fake metrics so the end-to-end pipeline can be tested safely.
        """
        if dry_run:
            sharpe = round(random.uniform(0.6, 2.0), 3)
            fitness = round(random.uniform(0.5, 1.5), 3)
            turnover = round(random.uniform(0.15, 0.8), 3)
            margin = round(random.uniform(0.001, 0.02), 4)
            return {
                "brain_alpha_id": f"DRY{abs(hash(expression)) % 10_000_000}",
                "sharpe": sharpe,
                "fitness": fitness,
                "turnover": turnover,
                "margin": margin,
                "returns": round(sharpe * 0.03, 4),
                "drawdown": round(random.uniform(0.02, 0.2), 4),
                "status": "COMPLETE",
                "settings": settings,
            }
        if not self.session:
            raise RuntimeError("live mode requires a logged-in session")

        simulation_data = {
            "type": "REGULAR",
            "settings": {
                "instrumentType": "EQUITY",
                "region": settings.get("region", "USA"),
                "universe": settings.get("universe", "TOP3000"),
                "delay": settings.get("delay", 1),
                "decay": settings.get("decay", 4),
                "neutralization": settings.get("neutralization", "SUBINDUSTRY"),
                "truncation": settings.get("truncation", 0.08),
                "pasteurization": "ON",
                "testPeriod": "P0Y",
                "unitHandling": "VERIFY",
                "nanHandling": "ON",
                "language": "FASTEXPR",
                "visualization": False,
            },
            "regular": expression,
        }
        response = self.session.post("https://api.worldquantbrain.com/simulations", json=simulation_data, timeout=60)
        progress_url = response.headers.get("Location", "")
        if not progress_url:
            raise RuntimeError(f"missing progress URL: {response.status_code} {response.text[:200]}")

        progress_data = self._poll_progress(progress_url)
        alpha_id = self._extract_alpha_id(progress_data)
        metrics = self._fetch_alpha_metrics(alpha_id) if alpha_id else {}
        return {
            "brain_alpha_id": alpha_id or "",
            "status": progress_data.get("status", "UNKNOWN"),
            "progress_url": progress_url,
            "sharpe": metrics.get("sharpe"),
            "fitness": metrics.get("fitness"),
            "turnover": metrics.get("turnover"),
            "margin": metrics.get("margin"),
            "returns": metrics.get("returns"),
            "drawdown": metrics.get("drawdown"),
            "settings": settings,
            "raw_progress": progress_data,
        }

    def submit_multi_simulation(
        self,
        expressions: List[str],
        settings: Dict[str, Any],
        dry_run: bool = True,
    ) -> List[Dict[str, Any]]:
        if not dry_run and not self.session:
            raise RuntimeError("live mode requires a logged-in session")
        return [self.submit_simulation(exp, settings, dry_run=dry_run) for exp in expressions]

    def check_submission(self, alpha_id: str, dry_run: bool = True) -> Dict[str, Any]:
        if dry_run:
            sc = round(random.uniform(0.2, 0.9), 4)
            pc = round(random.uniform(0.2, 0.9), 4)
            ok = sc < 0.7 and pc < 0.7
            return {
                "check_status": "PASS" if ok else "FAIL",
                "self_correlation": sc,
                "production_correlation": pc,
                "payload": {"mode": "dry"},
            }
        if not self.session:
            raise RuntimeError("live mode requires a logged-in session")
        url = f"https://api.worldquantbrain.com/alphas/{alpha_id}/check"
        while True:
            result = self.session.get(url, timeout=30)
            retry_after = result.headers.get("Retry-After")
            if retry_after:
                sleep(float(retry_after))
                continue
            data = result.json()
            checks = data.get("is", {}).get("checks", [])
            if not checks:
                return {"check_status": "UNKNOWN", "self_correlation": None, "production_correlation": None, "payload": data}
            sc = None
            pc = None
            fail = False
            for item in checks:
                name = item.get("name", "")
                if name == "SELF_CORRELATION":
                    sc = item.get("value")
                if "PRODUCTION_CORRELATION" in name or "PRO_CORRELATION" in name:
                    pc = item.get("value")
                if item.get("result") == "FAIL":
                    fail = True
            return {
                "check_status": "FAIL" if fail else "PASS",
                "self_correlation": sc,
                "production_correlation": pc,
                "payload": data,
            }

    def _poll_progress(self, progress_url: str) -> Dict[str, Any]:
        while True:
            progress = self.session.get(progress_url, timeout=60)
            retry_after = progress.headers.get("Retry-After")
            if retry_after:
                sleep(float(retry_after))
                continue
            return progress.json()

    @staticmethod
    def _extract_alpha_id(progress_data: Dict[str, Any]) -> str:
        alpha = progress_data.get("alpha")
        if isinstance(alpha, str):
            return alpha
        if isinstance(alpha, dict):
            return alpha.get("id", "")
        return ""

    def _fetch_alpha_metrics(self, alpha_id: str) -> Dict[str, Any]:
        if not alpha_id:
            return {}
        url = f"https://api.worldquantbrain.com/alphas/{alpha_id}"
        data = self.session.get(url, timeout=60).json()
        is_block = data.get("is", {})
        return {
            "sharpe": is_block.get("sharpe"),
            "fitness": is_block.get("fitness"),
            "turnover": is_block.get("turnover"),
            "margin": is_block.get("margin"),
            "returns": is_block.get("returns"),
            "drawdown": is_block.get("drawdown"),
        }
