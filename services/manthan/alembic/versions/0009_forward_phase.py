"""forward_phase: the verdict of a paper trial on days after the locked period, once per strategy (0053).

Revision ID: 0009
Revises: 0008
"""

from alembic import op

revision = "0009"
down_revision = "0008"
branch_labels = None
depends_on = None

_DROP_CHECK = "alter table research.strategy_run drop constraint strategy_run_phase_check"
_ADD_CHECK = "alter table research.strategy_run add constraint strategy_run_phase_check check (phase in ({phases}))"


def upgrade() -> None:
    op.execute(_DROP_CHECK)
    op.execute(_ADD_CHECK.format(phases="'development', 'long_history', 'locked', 'forward'"))
    op.execute(
        "create unique index strategy_run_forward_uidx on research.strategy_run (strategy, mode) "
        "where phase = 'forward'"
    )


def downgrade() -> None:
    op.execute("drop index research.strategy_run_forward_uidx")
    op.execute(_DROP_CHECK)
    # not valid: a recorded verdict stays, only new ones are refused
    op.execute(_ADD_CHECK.format(phases="'development', 'long_history', 'locked'") + " not valid")
