"""paper_report_phase: how far paper trading matches the backtest, one row per report (0056).

Revision ID: 0010
Revises: 0009
"""

from alembic import op

revision = "0010"
down_revision = "0009"
branch_labels = None
depends_on = None

_DROP_CHECK = "alter table research.strategy_run drop constraint strategy_run_phase_check"
_ADD_CHECK = "alter table research.strategy_run add constraint strategy_run_phase_check check (phase in ({phases}))"
_BEFORE = "'development', 'long_history', 'locked', 'forward'"


def upgrade() -> None:
    op.execute(_DROP_CHECK)
    op.execute(_ADD_CHECK.format(phases=f"{_BEFORE}, 'paper_report'"))


def downgrade() -> None:
    op.execute(_DROP_CHECK)
    # not valid: stored reports stay, only new ones are refused
    op.execute(_ADD_CHECK.format(phases=_BEFORE) + " not valid")
