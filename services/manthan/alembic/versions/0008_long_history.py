"""long_history: daily prices and 8-hour funding from before Delta's history, for one lab phase (0052).

Revision ID: 0008
Revises: 0007
"""

from alembic import op

revision = "0008"
down_revision = "0007"
branch_labels = None
depends_on = None

_DROP_CHECK = "alter table research.strategy_run drop constraint strategy_run_phase_check"
_ADD_CHECK = "alter table research.strategy_run add constraint strategy_run_phase_check check (phase in ({phases}))"


def upgrade() -> None:
    op.execute(
        """
        create table research.daily_candle (
            symbol    text not null,
            open_time timestamptz not null,
            open      numeric not null,
            high      numeric not null,
            low       numeric not null,
            close     numeric not null,
            volume    numeric not null,
            source    text not null default 'coinbase',
            primary key (symbol, open_time)
        )
        """
    )
    op.execute(
        """
        create table research.funding_rate_8h (
            symbol       text not null,
            funding_time timestamptz not null,
            rate_pct_8h  numeric not null,
            source       text not null default 'binance',
            primary key (symbol, funding_time)
        )
        """
    )
    op.execute(_DROP_CHECK)
    op.execute(_ADD_CHECK.format(phases="'development', 'long_history', 'locked'"))


def downgrade() -> None:
    op.execute(_DROP_CHECK)
    # not valid: recorded long-history tries stay, only new ones are refused
    op.execute(_ADD_CHECK.format(phases="'development', 'locked'") + " not valid")
    op.execute("drop table research.funding_rate_8h")
    op.execute("drop table research.daily_candle")
