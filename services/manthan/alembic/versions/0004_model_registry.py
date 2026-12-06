"""experiment (every run, failed ones included) and model_version (registered models).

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
        create table research.experiment (
            id          uuid primary key,
            created_at  timestamptz not null default now(),
            symbol      text not null,
            range_start timestamptz not null,
            range_end   timestamptz not null,
            params      jsonb not null,
            status      text not null check (status in ('ok', 'failed')),
            reason      text,
            error       text,
            metrics     jsonb not null,
            code_hash   jsonb not null
        )
        """
    )
    op.execute(
        """
        create table research.model_version (
            id              uuid primary key,
            name            text not null,
            version         int not null,
            experiment_id   uuid not null references research.experiment (id),
            created_at      timestamptz not null default now(),
            train_start     timestamptz not null,
            train_end       timestamptz not null,
            features        jsonb not null,
            params          jsonb not null,
            threshold       double precision not null,
            artifact_path   text not null,
            artifact_sha256 text not null,
            status          text not null check (status in ('candidate', 'shadow', 'paper', 'live', 'retired')),
            unique (name, version)
        )
        """
    )


def downgrade() -> None:
    op.execute("drop table research.model_version")
    op.execute("drop table research.experiment")
