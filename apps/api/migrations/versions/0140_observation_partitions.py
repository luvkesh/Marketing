"""metric_observation monthly partitions

Backlog 9.5.3 (deferred since PR #17). ``metric_observation`` becomes a table partitioned by
month of ``period_start``. It is append-only, so the conversion is a copy inside this
migration; the downgrade copies the rows back into one plain table.

A partition key has to be part of every unique constraint, so the primary key becomes
``(id, period_start)`` and a correction's foreign key carries ``period_start`` too. That
changes nothing in what is allowed: a correction already keeps the period it corrects
(``measurement.service._check_supersedes``), and ids are uuid7.

Partitions are made by ``mos_metric_observation_partitions(first, last)``, which this
migration calls for the 36 months before and 12 after the current one and which
``mos.cli observation-partitions`` calls again (each deploy, and monthly). A row outside every
monthly partition (a very old date, or a ``lifetime`` row) lands in
``metric_observation_default``; making its month's partition later moves it out.

Only the parent carries grants and the row-level security policy. Partitions have no grants,
so the app and purge roles reach rows only through the parent, where the policy applies.

Revision ID: 0140
Revises: 0118
"""

from alembic import op

from mos.core.rls import enable_tenant_rls, grant_dml, grant_purge

revision = "0140"
down_revision = "0118"
branch_labels = None
depends_on = None

COLUMNS = """
    organization_id uuid NOT NULL,
    brand_id uuid NOT NULL,
    data_source_id uuid NOT NULL,
    sync_run_id uuid NOT NULL,
    metric_key varchar(64) NOT NULL,
    channel varchar(40),
    entity_type varchar(40),
    entity_id varchar(200),
    period_start date NOT NULL,
    period_end date NOT NULL,
    grain varchar(10) NOT NULL,
    value numeric(30, 6),
    value_status varchar(10) NOT NULL,
    currency varchar(3),
    dimensions jsonb NOT NULL,
    data_realm varchar(10) NOT NULL,
    supersedes_id uuid,
    observed_at timestamptz NOT NULL DEFAULT now(),
    id uuid NOT NULL,
"""

NAMES = (
    "organization_id, brand_id, data_source_id, sync_run_id, metric_key, channel, entity_type, "
    "entity_id, period_start, period_end, grain, value, value_status, currency, dimensions, "
    "data_realm, supersedes_id, observed_at, id"
)

CHECKS = """
    CONSTRAINT ck_metric_observation_value_matches_status
        CHECK ((value_status = 'present') = (value IS NOT NULL)),
    CONSTRAINT ck_metric_observation_currency_format
        CHECK (currency IS NULL OR currency ~ '^[A-Z]{3}$'),
    CONSTRAINT ck_metric_observation_realm_valid
        CHECK (data_realm IN ('live', 'demo', 'test')),
    CONSTRAINT ck_metric_observation_grain_valid
        CHECK (grain IN ('day', 'week', 'month', 'quarter', 'year', 'lifetime')),
    CONSTRAINT ck_metric_observation_value_status_valid
        CHECK (value_status IN ('present', 'missing', 'withheld')),
    CONSTRAINT ck_metric_observation_period_order CHECK (period_end >= period_start),
    CONSTRAINT fk_metric_observation_organization_id_brand_id_brand
        FOREIGN KEY (organization_id, brand_id) REFERENCES brand (organization_id, id)
        ON DELETE CASCADE,
    CONSTRAINT fk_metric_observation_source_realm
        FOREIGN KEY (organization_id, data_source_id, data_realm)
        REFERENCES data_source (organization_id, id, data_realm),
    CONSTRAINT fk_metric_observation_organization_id_sync_run_id_sync_run
        FOREIGN KEY (organization_id, sync_run_id) REFERENCES sync_run (organization_id, id),
"""

# The partitioned table's keys: every unique constraint carries period_start.
PARTITIONED_KEYS = """
    CONSTRAINT pk_metric_observation PRIMARY KEY (id, period_start),
    CONSTRAINT uq_metric_observation_organization_id_id_period_start
        UNIQUE (organization_id, id, period_start),
    CONSTRAINT uq_metric_observation_supersedes_id_period_start
        UNIQUE (supersedes_id, period_start),
    CONSTRAINT fk_metric_observation_supersedes
        FOREIGN KEY (organization_id, supersedes_id, period_start)
        REFERENCES {table} (organization_id, id, period_start)
"""

# Migration 0006's keys, for the downgrade.
PLAIN_KEYS = """
    CONSTRAINT pk_metric_observation PRIMARY KEY (id),
    CONSTRAINT uq_metric_observation_organization_id_id UNIQUE (organization_id, id),
    CONSTRAINT uq_metric_observation_supersedes_id UNIQUE (supersedes_id),
    CONSTRAINT fk_metric_observation_organization_id_supersedes_id_metric_observation
        FOREIGN KEY (organization_id, supersedes_id)
        REFERENCES {table} (organization_id, id)
"""

ENSURE_FUNCTION = """
CREATE OR REPLACE FUNCTION mos_metric_observation_partitions(first_month date, last_month date)
RETURNS integer LANGUAGE plpgsql AS $$
DECLARE
    m date := date_trunc('month', first_month)::date;
    stop date := date_trunc('month', last_month)::date;
    part text;
    made integer := 0;
BEGIN
    WHILE m <= stop LOOP
        part := 'metric_observation_' || to_char(m, 'YYYY_MM');
        IF to_regclass(part) IS NULL THEN
            -- Rows of this month already in the default partition move into the new one.
            -- They leave in one statement (a correction keeps its period, so it goes with
            -- the row it corrects) and come back in one statement.
            CREATE TEMP TABLE mos_moving ON COMMIT DROP AS
                WITH gone AS (
                    DELETE FROM metric_observation_default
                    WHERE period_start >= m AND period_start < (m + interval '1 month')::date
                    RETURNING *
                ) SELECT * FROM gone;
            EXECUTE format(
                'CREATE TABLE %I PARTITION OF metric_observation FOR VALUES FROM (%L) TO (%L)',
                part, m, (m + interval '1 month')::date
            );
            EXECUTE format('INSERT INTO %I SELECT * FROM mos_moving', part);
            DROP TABLE mos_moving;
            made := made + 1;
        END IF;
        m := (m + interval '1 month')::date;
    END LOOP;
    RETURN made;
END $$
"""

INDEXES = (
    "CREATE INDEX ix_metric_observation_lookup ON metric_observation "
    "(organization_id, brand_id, data_realm, metric_key, period_start)",
    "CREATE INDEX ix_metric_observation_organization_id ON metric_observation (organization_id)",
    "CREATE INDEX ix_metric_observation_period_brin ON metric_observation USING brin "
    "(period_start)",
)

OLD_INDEXES = (
    "pk_metric_observation",
    "uq_metric_observation_organization_id_id",
    "uq_metric_observation_supersedes_id",
    "ix_metric_observation_lookup",
    "ix_metric_observation_organization_id",
    "ix_metric_observation_period_brin",
)

NEW_INDEXES = (
    "pk_metric_observation",
    "uq_metric_observation_organization_id_id_period_start",
    "uq_metric_observation_supersedes_id_period_start",
    "ix_metric_observation_lookup",
    "ix_metric_observation_organization_id",
    "ix_metric_observation_period_brin",
)


def _set_aside(indexes: tuple[str, ...]) -> None:
    """Move the current table out of the way: its index names are schema-wide."""
    op.execute("ALTER TABLE metric_observation NO FORCE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE metric_observation RENAME TO metric_observation_old")
    for name in indexes:
        op.execute(f"ALTER INDEX {name} RENAME TO {name}_old")  # nosemgrep


def _finish() -> None:
    # The copy ran as the owner before row-level security was on (it is forced even for the
    # owner once enabled).
    op.execute(
        f"INSERT INTO metric_observation ({NAMES}) SELECT {NAMES} FROM metric_observation_old"  # noqa: S608 # nosemgrep
    )
    op.execute("DROP TABLE metric_observation_old")
    for statement in INDEXES:
        op.execute(statement)
    enable_tenant_rls("metric_observation")
    grant_dml("metric_observation", append_only=True)
    grant_purge("metric_observation")


def upgrade() -> None:
    _set_aside(OLD_INDEXES)
    keys = PARTITIONED_KEYS.format(table="metric_observation")
    op.execute(
        f"CREATE TABLE metric_observation ({COLUMNS}{CHECKS}{keys}) "  # nosemgrep
        "PARTITION BY RANGE (period_start)"
    )
    op.execute("CREATE TABLE metric_observation_default PARTITION OF metric_observation DEFAULT")
    op.execute(ENSURE_FUNCTION)
    op.execute(
        "SELECT mos_metric_observation_partitions("
        "(date_trunc('month', now()) - interval '36 months')::date, "
        "(date_trunc('month', now()) + interval '12 months')::date)"
    )
    _finish()


def downgrade() -> None:
    _set_aside(NEW_INDEXES)
    keys = PLAIN_KEYS.format(table="metric_observation")
    op.execute(f"CREATE TABLE metric_observation ({COLUMNS}{CHECKS}{keys})")  # nosemgrep
    _finish()
    op.execute("DROP FUNCTION mos_metric_observation_partitions(date, date)")
