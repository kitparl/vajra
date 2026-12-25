"""momentum_decision: one row for every day the momentum paper trial decided on, trade or not (0053)."""

from alembic import op

revision = "0008"
down_revision = "0007"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
        create table signal.momentum_decision (
            symbol        text not null,
            day           date not null,
            decided_at    timestamptz not null,
            close         numeric,
            close_28d_ago numeric,
            target        smallint check (target in (0, 1)),
            position      bigint not null,
            owned         boolean not null,
            action        text not null check (action in ('BUY', 'SELL', 'NONE', 'SKIPPED')),
            signal_id     uuid,
            reason        text,
            primary key (symbol, day),
            check ((action in ('BUY', 'SELL')) = (signal_id is not null)),
            check ((action = 'SKIPPED') = (target is null))
        )
    """)


def downgrade() -> None:
    op.execute("drop table signal.momentum_decision")
