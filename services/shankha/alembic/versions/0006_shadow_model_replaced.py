"""shadow_decision.status gains 'model_replaced': an open row left behind by an older model version.

Revision ID: 0006
Revises: 0005
"""

from alembic import op

revision = "0006"
down_revision = "0005"
branch_labels = None
depends_on = None

_OLD = "('open', 'closed', 'no_features', 'error')"
_NEW = "('open', 'closed', 'no_features', 'error', 'model_replaced')"


def _set_status_check(allowed: str) -> None:
    op.execute("alter table signal.shadow_decision drop constraint shadow_decision_status_check")
    op.execute(
        f"alter table signal.shadow_decision add constraint shadow_decision_status_check check (status in {allowed})"
    )


def upgrade() -> None:
    _set_status_check(_NEW)


def downgrade() -> None:
    op.execute("update signal.shadow_decision set status = 'error' where status = 'model_replaced'")
    _set_status_check(_OLD)
