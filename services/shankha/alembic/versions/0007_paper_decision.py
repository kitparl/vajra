"""Paper eligibility audit and durable venue restriction for pending signals."""

from alembic import op

revision = "0007"
down_revision = "0006"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("alter table signal.signal_log add column paper_only boolean not null default false")
    op.execute("""
        create table signal.paper_decision (
            strategy text not null,
            symbol text not null,
            decision_time timestamptz not null,
            created_at timestamptz not null default now(),
            manifest_sha256 text,
            model_name text,
            model_version integer,
            features jsonb,
            probability double precision check (probability between 0 and 1),
            threshold double precision check (threshold between 0 and 1),
            verdict text not null check (verdict in ('allow', 'block', 'no_features', 'error')),
            reason text,
            signal_id uuid,
            primary key (strategy, symbol, decision_time),
            check ((verdict = 'allow') = (signal_id is not null))
        )
    """)
    op.execute("create index paper_decision_time_idx on signal.paper_decision (decision_time desc)")


def downgrade() -> None:
    op.execute("drop table signal.paper_decision")
    op.execute("alter table signal.signal_log drop column paper_only")
