"""model_promotion: audit of every registry promotion, with the gate report that allowed it.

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
        create table research.model_promotion (
            id          uuid primary key,
            model_id    uuid not null references research.model_version (id),
            from_status text not null,
            to_status   text not null,
            report      jsonb not null,
            created_at  timestamptz not null default now()
        )
        """
    )


def downgrade() -> None:
    op.execute("drop table research.model_promotion")
