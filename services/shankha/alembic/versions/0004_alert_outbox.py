"""alert_outbox: operator alerts kept until published to alert.raised (outbox, no expiry: late beats never).

Revision ID: 0004
Revises: 0003
"""

from alembic import op

revision = "0004"
down_revision = "0003"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """
        create table signal.alert_outbox (
            id           bigserial primary key,
            created_at   timestamptz not null,
            code         text not null,
            severity     text not null,
            message      text not null,
            published_at timestamptz,
            failed_at    timestamptz
        )
        """
    )
    op.execute(
        "create index alert_outbox_unpublished_idx on signal.alert_outbox (created_at) "
        "where published_at is null and failed_at is null"
    )


def downgrade() -> None:
    op.execute("drop table signal.alert_outbox")
