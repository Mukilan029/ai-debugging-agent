from alembic import op

revision = "001"
down_revision = None
tables = [
    "repositories",
    "findings",
    "test_runs",
    "fix_attempts",
    "environments",
    "events",
    "model_usage",
    "artifacts",
    "benchmark_results",
]


def upgrade():
    op.execute(
        "create table runs(id text primary key,created real,started real,finished real,status text,input text,parent text,sha text,arm text,cost real default 0,tokens integer default 0,cancelled integer default 0)"
    )
    for t in tables:
        op.execute(
            f"create table {t}(id integer primary key,run_id text references runs(id),ts real,data json)"
        )
        op.execute(f"create index ix_{t} on {t}(run_id,id)")


def downgrade():
    for t in reversed(tables):
        op.drop_table(t)
    op.drop_table("runs")
