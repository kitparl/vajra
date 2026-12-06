"""shadow_decision: what the shadow model would have done at each SMA entry, and the virtual trade outcome.

Revision ID: 0005
Revises: 0004
"""

from alembic import op

revision = "0005"
down_revision = "0004"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """
        create table signal.shadow_decision (
            id                 uuid primary key,
            model_name         text not null,
            model_version      int not null,
            symbol             text not null,
            signal_id          uuid,
            decision_time      timestamptz not null,
            created_at         timestamptz not null,
            probability        double precision,
            would_allow        boolean,
            features           jsonb,
            status             text not null check (status in ('open', 'closed', 'no_features', 'error')),
            reason             text,
            entry_time         timestamptz,
            entry_price        numeric,
            exit_decision_time timestamptz,
            exit_time          timestamptz,
            exit_price         numeric,
            gross_pnl          numeric,
            fees               numeric,
            net_pnl            numeric
        )
        """
    )
    op.execute(
        "create unique index shadow_decision_uidx "
        "on signal.shadow_decision (model_name, model_version, symbol, decision_time)"
    )
    # the virtual book is long-only with one position: at most one open decision per model version and symbol
    op.execute(
        "create unique index shadow_decision_open_uidx "
        "on signal.shadow_decision (model_name, model_version, symbol) where status = 'open'"
    )


def downgrade() -> None:
    op.execute("drop table signal.shadow_decision")
