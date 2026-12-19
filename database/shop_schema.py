"""Shared startup/Alembic migration. Existing invoices have no snapshot."""

import sqlalchemy as sa


def upgrade(conn):
    if conn.dialect.name == "postgresql":
        conn.execute(sa.text("SELECT pg_advisory_xact_lock(520052)"))
    cols = {c["name"] for c in sa.inspect(conn).get_columns("payments")}
    for key, kind in [
        ("request_id", "UUID" if conn.dialect.name == "postgresql" else "CHAR(32)"),
        ("snapshot", "JSON"),
        ("checkout_url", "TEXT"),
    ]:
        if key not in cols:
            conn.exec_driver_sql(f"ALTER TABLE payments ADD COLUMN {key} {kind}")
    conn.exec_driver_sql(
        "CREATE UNIQUE INDEX IF NOT EXISTS uq_payment_request ON payments (user_id, request_id)"
    )
    conn.exec_driver_sql(
        "CREATE INDEX IF NOT EXISTS ix_shop_pending ON payments (user_id, status, created_at)"
    )
    conn.exec_driver_sql("""CREATE TABLE IF NOT EXISTS shop_receipts (
        user_id BIGINT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
        request_id UUID NOT NULL, code VARCHAR(50) NOT NULL, price INTEGER NOT NULL,
        created_at TIMESTAMP WITH TIME ZONE DEFAULT CURRENT_TIMESTAMP NOT NULL,
        PRIMARY KEY (user_id, request_id))""")
