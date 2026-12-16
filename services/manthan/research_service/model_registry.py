"""Experiment log, model registry and artifact files (tables research.experiment, research.model_version).

Artifacts are joblib (pickle) files under `artifacts_dir`. The registry stores each file's sha256 and
`load_artifact` checks it before unpickling, so a tampered or swapped file is never loaded.
"""

import hashlib
import io
import json
import logging
import subprocess
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import joblib
import vajra_strategies
from sqlalchemy import Engine, text
from sqlalchemy.engine import Connection, Row

from research_service.promotion_gate import GateReport

MODEL_NAME = "sma_regime_filter"
STATUS_CANDIDATE = "candidate"
STATUS_SHADOW = "shadow"
STATUS_PAPER = "paper"
_GIT_TIMEOUT_SECONDS = 2
# first key of the two-key advisory lock: keeps research locks apart from other services' keys
LOCK_NAMESPACE = 0x52455345
_log = logging.getLogger(__name__)
# research_service itself (folds, purge, model config, fills); git is not available in the container
_RESEARCH_PACKAGE = Path(__file__).resolve().parent
UNKNOWN = "unknown"


class ArtifactIntegrityError(Exception):
    """The artifact file is missing or does not match the registered sha256."""


class InvalidTransition(Exception):
    """The model is not in the status this change requires (another call may have changed it first)."""


@dataclass(frozen=True)
class ExperimentRecord:
    id: uuid.UUID
    created_at: datetime
    symbol: str
    range_start: datetime
    range_end: datetime
    params: dict[str, Any]
    status: str
    reason: str | None
    error: str | None
    metrics: dict[str, Any]
    code_hash: dict[str, Any]


@dataclass(frozen=True)
class ModelVersion:
    id: uuid.UUID
    name: str
    version: int
    experiment_id: uuid.UUID
    created_at: datetime
    train_start: datetime
    train_end: datetime
    features: list[str]
    params: dict[str, Any]
    threshold: float
    artifact_path: str
    artifact_sha256: str
    status: str


@dataclass(frozen=True)
class CandidateModel:
    model: Any
    train_start: datetime
    train_end: datetime
    features: list[str]
    params: dict[str, Any]
    threshold: float


def _sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def load_artifact(model_version: ModelVersion) -> Any:
    """Unpickle the model only if the file exists and matches the registered sha256."""
    path = Path(model_version.artifact_path)
    try:
        data = path.read_bytes()
    except OSError as error:
        raise ArtifactIntegrityError(f"artifact unreadable: {path}") from error
    if hashlib.sha256(data).hexdigest() != model_version.artifact_sha256:
        raise ArtifactIntegrityError(f"artifact sha256 mismatch for {path}")
    return joblib.load(io.BytesIO(data))  # the hashed bytes, never a second read of the path


def _git(args: list[str], cwd: Path) -> str | None:
    try:
        done = subprocess.run(  # noqa: S603 - fixed argv, no shell
            ["git", *args],
            cwd=cwd,
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            timeout=_GIT_TIMEOUT_SECONDS,
            check=True,
        )
    except OSError, subprocess.SubprocessError:
        return None
    return done.stdout.strip()


def _sources_hash(package: Path) -> str:
    """sha256 over the package's .py files, never raising: a log field must not stop an experiment being recorded."""
    try:
        digest = hashlib.sha256()
        for source in sorted(package.rglob("*.py")):
            digest.update(source.relative_to(package).as_posix().encode())
            digest.update(source.read_bytes())
        return digest.hexdigest()
    except Exception:  # noqa: BLE001
        return UNKNOWN


def code_hash() -> dict[str, Any]:
    """Git HEAD, dirty flag and the sha256 of the vajra_strategies and research_service sources. Never raises."""
    package = Path(vajra_strategies.__file__).resolve().parent
    strategies = _sources_hash(package)
    head = _git(["rev-parse", "HEAD"], package)
    status = _git(["status", "--porcelain"], package) if head else None
    return {
        "git": head or UNKNOWN,
        "dirty": None if status is None else bool(status),
        "strategies": strategies,
        "research": _sources_hash(_RESEARCH_PACKAGE),
    }


def _utc(moment: datetime) -> datetime:
    return moment.astimezone(UTC)


def _experiment(row: Row[Any]) -> ExperimentRecord:
    return ExperimentRecord(**row._mapping)


def _model(row: Row[Any]) -> ModelVersion:
    return ModelVersion(**row._mapping)


_EXPERIMENT_COLUMNS = (
    "id, created_at, symbol, range_start, range_end, params, status, reason, error, metrics, code_hash"
)
_MODEL_COLUMNS = (
    "id, name, version, experiment_id, created_at, train_start, train_end, features, params, threshold, "
    "artifact_path, artifact_sha256, status"
)


class ModelRegistry:
    def __init__(self, engine: Engine, artifacts_dir: Path) -> None:
        self._engine = engine
        self._artifacts_dir = artifacts_dir.resolve()

    @property
    def artifacts_dir(self) -> Path:
        return self._artifacts_dir

    def record(
        self,
        *,
        symbol: str,
        range_start: datetime,
        range_end: datetime,
        params: dict[str, Any],
        status: str,
        reason: str | None,
        error: str | None,
        metrics: dict[str, Any],
        code: dict[str, Any],
        candidate: CandidateModel | None,
    ) -> tuple[ExperimentRecord, ModelVersion | None]:
        """Insert the experiment and, with a candidate, its next model version, in one transaction.

        The artifact file is written inside the transaction (its name needs the version) and deleted
        again if the database write fails, so no file is left without a registry row.
        """
        experiment_id = uuid.uuid4()
        written: list[Path] = []  # tracked before dumping, so a partial file is cleaned up too
        row = {
            "id": experiment_id,
            "symbol": symbol,
            "range_start": range_start,
            "range_end": range_end,
            "params": json.dumps(params),
            "status": status,
            "reason": reason,
            "error": error,
            "metrics": json.dumps(metrics),
            "code": json.dumps(code),
        }
        model_id: uuid.UUID | None = None
        try:
            with self._engine.begin() as conn:
                self._insert_experiment(conn, row)
                if candidate is not None:
                    model_id = self._insert_model(conn, experiment_id, candidate, written)
        except Exception as failure:
            for path in written:
                path.unlink(missing_ok=True)
            if candidate is None:
                raise
            # keep the log honest: the run happened, only registering its model failed
            _log.error("model registration failed for experiment %s", experiment_id, exc_info=failure)
            model_id = None
            with self._engine.begin() as conn:
                self._insert_experiment(
                    conn,
                    row | {"status": "failed", "error": f"model_registration_failed: {type(failure).__name__}"},
                )
        experiment = self.get_experiment(experiment_id)
        assert experiment is not None
        return experiment, None if model_id is None else self.get_model(model_id)

    @staticmethod
    def _insert_experiment(conn: Connection, row: dict[str, Any]) -> None:
        conn.execute(
            text(
                "insert into research.experiment "
                "(id, symbol, range_start, range_end, params, status, reason, error, metrics, code_hash) "
                "values (:id, :symbol, :range_start, :range_end, cast(:params as jsonb), :status, :reason, "
                ":error, cast(:metrics as jsonb), cast(:code as jsonb))"
            ),
            row,
        )

    def _insert_model(
        self, conn: Connection, experiment_id: uuid.UUID, candidate: CandidateModel, written: list[Path]
    ) -> uuid.UUID:
        # serialises version numbering per name, including the very first version
        conn.execute(
            text("select pg_advisory_xact_lock(:namespace, hashtext(:name))"),
            {"namespace": LOCK_NAMESPACE, "name": MODEL_NAME},
        )
        latest = conn.execute(
            text("select coalesce(max(version), 0) from research.model_version where name = :name"),
            {"name": MODEL_NAME},
        ).scalar_one()
        version = latest + 1
        self._artifacts_dir.mkdir(parents=True, exist_ok=True)
        path = self._artifacts_dir / f"{MODEL_NAME}-v{version}.joblib"
        written.append(path)
        joblib.dump(candidate.model, path)
        model_id = uuid.uuid4()
        conn.execute(
            text(
                "insert into research.model_version "
                "(id, name, version, experiment_id, train_start, train_end, features, params, threshold, "
                "artifact_path, artifact_sha256, status) "
                "values (:id, :name, :version, :experiment_id, :train_start, :train_end, cast(:features as jsonb), "
                "cast(:params as jsonb), :threshold, :path, :sha, :status)"
            ),
            {
                "id": model_id,
                "name": MODEL_NAME,
                "version": version,
                "experiment_id": experiment_id,
                "train_start": _utc(candidate.train_start),
                "train_end": _utc(candidate.train_end),
                "features": json.dumps(candidate.features),
                "params": json.dumps(candidate.params),
                "threshold": candidate.threshold,
                "path": str(path),
                "sha": _sha256_file(path),
                "status": STATUS_CANDIDATE,
            },
        )
        return model_id

    def get_experiment(self, experiment_id: uuid.UUID) -> ExperimentRecord | None:
        with self._engine.connect() as conn:
            row = conn.execute(
                text(f"select {_EXPERIMENT_COLUMNS} from research.experiment where id = :id"), {"id": experiment_id}
            ).one_or_none()
        return None if row is None else _experiment(row)

    def list_experiments(self, limit: int) -> list[ExperimentRecord]:
        with self._engine.connect() as conn:
            rows = conn.execute(
                text(f"select {_EXPERIMENT_COLUMNS} from research.experiment order by created_at desc limit :limit"),
                {"limit": limit},
            ).all()
        return [_experiment(r) for r in rows]

    def get_model(self, model_id: uuid.UUID) -> ModelVersion | None:
        with self._engine.connect() as conn:
            row = conn.execute(
                text(f"select {_MODEL_COLUMNS} from research.model_version where id = :id"), {"id": model_id}
            ).one_or_none()
        return None if row is None else _model(row)

    def model_for_experiment(self, experiment_id: uuid.UUID) -> ModelVersion | None:
        with self._engine.connect() as conn:
            row = conn.execute(
                text(f"select {_MODEL_COLUMNS} from research.model_version where experiment_id = :id"),
                {"id": experiment_id},
            ).one_or_none()
        return None if row is None else _model(row)

    @contextmanager
    def export_lock(self, model_id: uuid.UUID) -> Iterator[None]:
        """Serialize bundle replacement and manifest reads across exporting processes."""
        with self._engine.begin() as conn:
            conn.execute(
                text("select pg_advisory_xact_lock(:namespace, hashtext(:model))"),
                {"namespace": LOCK_NAMESPACE, "model": str(model_id)},
            )
            yield

    def mark_shadow(self, model_id: uuid.UUID) -> ModelVersion:
        """A concurrent promotion must never be undone by a slow shadow export."""
        with self._engine.begin() as conn:
            row = conn.execute(
                text(
                    f"update research.model_version set status = :status where id = :id "
                    f"and status in (:candidate, :status) returning {_MODEL_COLUMNS}"
                ),
                {"id": model_id, "status": STATUS_SHADOW, "candidate": STATUS_CANDIDATE},
            ).one_or_none()
        if row is None:
            raise InvalidTransition("model is no longer exportable to shadow")
        return _model(row)

    def promote_to_paper(self, model_id: uuid.UUID, report: GateReport) -> ModelVersion:
        """shadow -> paper with its audit row, in one transaction.

        The update is conditional on status 'shadow', so of two concurrent calls exactly one succeeds; the other
        raises InvalidTransition. Raises LookupError if the model does not exist.
        """
        with self._engine.begin() as conn:
            row = conn.execute(
                text(
                    "update research.model_version set status = :paper where id = :id and status = :shadow "
                    f"returning {_MODEL_COLUMNS}"
                ),
                {"id": model_id, "paper": STATUS_PAPER, "shadow": STATUS_SHADOW},
            ).one_or_none()
            if row is None:
                known = conn.execute(
                    text("select status from research.model_version where id = :id"), {"id": model_id}
                ).scalar_one_or_none()
                if known is None:
                    raise LookupError(f"model not found: {model_id}")
                raise InvalidTransition(f"model status is {known}, not {STATUS_SHADOW}")
            conn.execute(
                text(
                    "insert into research.model_promotion (id, model_id, from_status, to_status, report) "
                    "values (:id, :model_id, :from_status, :to_status, cast(:report as jsonb))"
                ),
                {
                    "id": uuid.uuid4(),
                    "model_id": model_id,
                    "from_status": STATUS_SHADOW,
                    "to_status": STATUS_PAPER,
                    "report": json.dumps(asdict(report)),
                },
            )
        return _model(row)

    def list_models(self) -> list[ModelVersion]:
        with self._engine.connect() as conn:
            rows = conn.execute(
                text(f"select {_MODEL_COLUMNS} from research.model_version order by created_at desc, version desc")
            ).all()
        return [_model(r) for r in rows]
