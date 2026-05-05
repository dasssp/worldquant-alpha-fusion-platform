from __future__ import annotations

from dataclasses import dataclass
from functools import lru_cache
from typing import Any, Dict

from backend.brain_api import BrainAPIClient
from backend.database import FusionDB
from backend.pipeline import PipelineService
from backend.repositories.candidate_repository import CandidateRepository
from backend.repositories.job_repository import JobRepository
from backend.repositories.result_repository import ResultRepository
from backend.settings import AppPaths, build_paths
from backend.template_engine import load_dataset_registry


@dataclass
class AppContext:
    paths: AppPaths
    db: FusionDB
    brain_client: BrainAPIClient
    dataset_registry: Dict[str, Any]
    pipeline: PipelineService
    candidates: CandidateRepository
    results: ResultRepository
    jobs: JobRepository

    def set_brain_client(self, brain_client: BrainAPIClient) -> None:
        self.brain_client = brain_client
        self.pipeline.brain_client = brain_client
        self.pipeline._sync_service_clients()


def create_context() -> AppContext:
    paths = build_paths()
    db = FusionDB(paths.db_path)
    db.init_schema()
    dataset_registry = load_dataset_registry(paths.dataset_registry_path)
    brain_client = BrainAPIClient(credentials=None)
    pipeline = PipelineService(db=db, brain_client=brain_client, dataset_registry=dataset_registry)
    return AppContext(
        paths=paths,
        db=db,
        brain_client=brain_client,
        dataset_registry=dataset_registry,
        pipeline=pipeline,
        candidates=pipeline.candidate_repo,
        results=pipeline.result_repo,
        jobs=pipeline.job_repo,
    )


@lru_cache(maxsize=1)
def get_context() -> AppContext:
    return create_context()


def reset_context_cache() -> None:
    get_context.cache_clear()
