from alembic import op
import sqlalchemy as sa

revision = "002"
down_revision = "001"


def upgrade():
    op.add_column("runs", sa.Column("owner", sa.String(), nullable=True))
    op.create_index("visitor_runs", "runs", ["owner", "created"])


def downgrade():
    op.drop_index("visitor_runs", table_name="runs")
    op.drop_column("runs", "owner")
