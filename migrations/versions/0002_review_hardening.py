"""Review hardening: sealed audit chain with sequence numbers, append-only trigger, proposal claim
version, message idempotency keys, job leases, learned rules that keep their approved version.

Existing audit rows are numbered in id order and re-chained with the sequence number in the hash
(the hash format gains `seq`). Run `verify` in Settings after upgrading.

Revision ID: 0002
"""

import hashlib
import json
from datetime import UTC

import sqlalchemy as sa
from alembic import op

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None

GENESIS = "0" * 64

APPEND_ONLY = """
CREATE OR REPLACE FUNCTION audit_log_append_only() RETURNS trigger AS $$
BEGIN
  IF TG_OP = 'DELETE' THEN
    RAISE EXCEPTION 'audit_log is append-only: rows cannot be deleted';
  END IF;
  IF OLD.seq IS NOT NULL THEN
    RAISE EXCEPTION 'audit_log is append-only: sealed rows cannot be changed';
  END IF;
  RETURN NEW;
END;
$$ LANGUAGE plpgsql;
CREATE TRIGGER audit_log_append_only BEFORE UPDATE OR DELETE ON audit_log
  FOR EACH ROW EXECUTE FUNCTION audit_log_append_only();
"""


def _hash(prev_hash: str, seq: int, row: sa.Row) -> str:
    ts = row.ts if row.ts.tzinfo else row.ts.replace(tzinfo=UTC)
    data = row.data if isinstance(row.data, dict) else json.loads(row.data)
    body = json.dumps(
        {
            "seq": seq,
            "ts": ts.astimezone(UTC).isoformat(),
            "actor": row.actor,
            "event": row.event,
            "entity": row.entity,
            "entity_id": row.entity_id,
            "data": data,
        },
        sort_keys=True,
        separators=(",", ":"),
        default=str,
    )
    return hashlib.sha256((prev_hash + body).encode("utf-8")).hexdigest()


def upgrade() -> None:
    big = sa.BigInteger().with_variant(sa.Integer(), "sqlite")
    with op.batch_alter_table("audit_log") as batch:
        batch.add_column(sa.Column("seq", big, nullable=True))
        batch.alter_column("prev_hash", existing_type=sa.String(64), nullable=True)
        batch.alter_column("hash", existing_type=sa.String(64), nullable=True)
        batch.create_unique_constraint("uq_audit_log_seq", ["seq"])

    connection = op.get_bind()
    rows = connection.execute(
        sa.text("SELECT id, ts, actor, event, entity, entity_id, data FROM audit_log ORDER BY id")
    ).fetchall()
    # Re-chain in two passes so the unique hash constraint never sees a duplicate mid-way.
    connection.execute(sa.text("UPDATE audit_log SET hash = NULL, prev_hash = NULL"))
    prev = GENESIS
    for seq, row in enumerate(rows, start=1):
        digest = _hash(prev, seq, row)
        connection.execute(
            sa.text("UPDATE audit_log SET seq = :seq, prev_hash = :prev, hash = :hash WHERE id = :id"),
            {"seq": seq, "prev": prev, "hash": digest, "id": row.id},
        )
        prev = digest

    if connection.dialect.name == "postgresql":
        op.execute(APPEND_ONLY)

    with op.batch_alter_table("proposals") as batch:
        batch.add_column(sa.Column("bundle_version", sa.String(16), nullable=True))
    with op.batch_alter_table("messages") as batch:
        batch.add_column(sa.Column("idempotency_key", sa.String(80), nullable=True))
        batch.create_unique_constraint("uq_messages_idempotency_key", ["idempotency_key"])
    with op.batch_alter_table("jobs") as batch:
        batch.add_column(sa.Column("locked_until", sa.DateTime(timezone=True), nullable=True))
    with op.batch_alter_table("learned_rules") as batch:
        batch.add_column(sa.Column("approved_definition", sa.JSON(), nullable=True))
    # Rules already approved keep applying through the new column.
    connection.execute(
        sa.text("UPDATE learned_rules SET approved_definition = definition WHERE status = 'approved'")
    )


def downgrade() -> None:
    connection = op.get_bind()
    if connection.dialect.name == "postgresql":
        op.execute("DROP TRIGGER IF EXISTS audit_log_append_only ON audit_log")
        op.execute("DROP FUNCTION IF EXISTS audit_log_append_only()")
    with op.batch_alter_table("learned_rules") as batch:
        batch.drop_column("approved_definition")
    with op.batch_alter_table("jobs") as batch:
        batch.drop_column("locked_until")
    with op.batch_alter_table("messages") as batch:
        batch.drop_constraint("uq_messages_idempotency_key", type_="unique")
        batch.drop_column("idempotency_key")
    with op.batch_alter_table("proposals") as batch:
        batch.drop_column("bundle_version")
    # Rows written after the upgrade may be unsealed; the old schema needs a hash on every row.
    connection.execute(sa.text("DELETE FROM audit_log WHERE hash IS NULL"))
    with op.batch_alter_table("audit_log") as batch:
        batch.drop_constraint("uq_audit_log_seq", type_="unique")
        batch.drop_column("seq")
        batch.alter_column("prev_hash", existing_type=sa.String(64), nullable=False)
        batch.alter_column("hash", existing_type=sa.String(64), nullable=False)
