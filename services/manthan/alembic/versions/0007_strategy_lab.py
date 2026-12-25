"""strategy_lab: funding history, and every Strategy Lab try (0051).

Revision ID: 0007
Revises: 0006
"""

from alembic import op

revision = "0007"
down_revision = "0006"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """
        create table research.funding_rate (
            symbol      text not null,
            open_time   timestamptz not null,
            rate_pct_8h numeric not null,
            primary key (symbol, open_time)
        )
        """
    )
    op.execute(
        """
        create table research.strategy_run (
            id          bigint generated always as identity primary key,
            created_at  timestamptz not null default now(),
            strategy    text not null,
            mode        text not null check (mode in ('long_only', 'long_short')),
            phase       text not null check (phase in ('development', 'locked')),
            range_start timestamptz not null,
            range_end   timestamptz not null,
            params      jsonb not null,
            metrics     jsonb not null,
            passed      boolean not null,
            code_hash   text not null
        )
        """
    )
    # the locked period may be looked at once per strategy, whatever the code does
    op.execute(
        "create unique index strategy_run_locked_uidx on research.strategy_run (strategy, mode) where phase = 'locked'"
    )


def downgrade() -> None:
    op.execute("drop table research.strategy_run")
    op.execute("drop table research.funding_rate")
