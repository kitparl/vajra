from dataclasses import dataclass
from datetime import datetime

from sqlalchemy import Connection, Engine, text

SIGNAL_EXPIRED = "SIGNAL_EXPIRED"
SHADOW_MODEL_UNAVAILABLE = "SHADOW_MODEL_UNAVAILABLE"
SHADOW_ERROR = "SHADOW_ERROR"
SHADOW_DRIFT = "SHADOW_DRIFT"
PAPER_FILTER_ERROR = "PAPER_FILTER_ERROR"
PAPER_MODEL_UNAVAILABLE = "PAPER_MODEL_UNAVAILABLE"
MOMENTUM_SKIPPED = "MOMENTUM_SKIPPED"
MOMENTUM_ERROR = "MOMENTUM_ERROR"
MOMENTUM_UNAVAILABLE = "MOMENTUM_UNAVAILABLE"
WARN = "WARN"


class UnbuildableAlert(Exception):
    """The row can never become a message (bad data); retrying cannot help."""


@dataclass(frozen=True)
class AlertRow:
    id: int
    created_at: datetime
    code: str
    severity: str
    message: str


def insert_alert(conn: Connection, created_at: datetime, code: str, severity: str, message: str) -> None:
    """Write on the caller's connection, so the alert commits or rolls back together with the event behind it."""
    sql = text(
        "insert into signal.alert_outbox (created_at, code, severity, message) "
        "values (:created_at, :code, :severity, :message)"
    )
    conn.execute(sql, {"created_at": created_at, "code": code, "severity": severity, "message": message})


class AlertOutbox:
    """Table signal.alert_outbox: alerts are stored first, then published to alert.raised. They never expire."""

    def __init__(self, engine: Engine) -> None:
        self._engine = engine

    def insert(self, created_at: datetime, code: str, severity: str, message: str) -> None:
        """For alerts with no event to commit together with."""
        with self._engine.begin() as conn:
            insert_alert(conn, created_at, code, severity, message)

    def unpublished(self, limit: int) -> list[AlertRow]:
        sql = text(
            "select id, created_at, code, severity, message from signal.alert_outbox "
            "where published_at is null and failed_at is null order by created_at, id limit :limit"
        )
        with self._engine.connect() as conn:
            return [AlertRow(*row) for row in conn.execute(sql, {"limit": limit})]

    def mark_published(self, alert_id: int, at: datetime) -> None:
        sql = text("update signal.alert_outbox set published_at = :at where id = :id")
        with self._engine.begin() as conn:
            conn.execute(sql, {"at": at, "id": alert_id})

    def mark_failed(self, alert_id: int, at: datetime) -> None:
        sql = text("update signal.alert_outbox set failed_at = :at where id = :id")
        with self._engine.begin() as conn:
            conn.execute(sql, {"at": at, "id": alert_id})
