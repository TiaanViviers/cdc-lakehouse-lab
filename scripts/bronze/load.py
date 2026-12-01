"""Append bounded synthetic v1 delivery batches to the guarded standalone lake."""

from contextlib import contextmanager
from io import BytesIO
import json
import re

from scripts.bronze.contract import (
    ContractError, MAX_DELIVERIES, canonical_line, digest, load_manifest, read_deliveries,
)
from scripts.bronze.verify import verify

TABLE = "lake.bronze.events"
AUTHOR = "bronze-loader"
COLUMNS = (
    "stream_id, generation_id, batch_id, delivery_seq, event_id, "
    "transaction_seq, record_kind, delivery_jsonl"
)


@contextmanager
def transaction(con):
    con.execute("BEGIN")
    try:
        yield
    except Exception:
        con.execute("ROLLBACK")
        raise
    # Reconcile a failed or unacknowledged COMMIT using a fresh guarded session.
    con.execute("COMMIT")


def initialize(con):
    with transaction(con):
        con.execute("CREATE SCHEMA IF NOT EXISTS lake.bronze")
        con.execute(f"""
            CREATE TABLE IF NOT EXISTS {TABLE} (
                stream_id VARCHAR NOT NULL,
                generation_id VARCHAR NOT NULL,
                batch_id VARCHAR NOT NULL,
                delivery_seq INTEGER NOT NULL,
                event_id VARCHAR NOT NULL,
                transaction_seq INTEGER NOT NULL,
                record_kind VARCHAR NOT NULL,
                delivery_jsonl VARCHAR NOT NULL
            )
        """)


def event_row(batch_id, delivery):
    return (
        delivery["stream_id"], delivery["generation_id"], batch_id, delivery["delivery_seq"],
        delivery["event_id"], delivery["transaction_seq"], delivery["record_kind"],
        canonical_line(delivery).decode("utf-8"),
    )


def snapshot_clause(snapshot_id):
    if snapshot_id is None:
        return ""
    if type(snapshot_id) is not int or snapshot_id < 0:
        raise ValueError("expected a nonnegative DuckLake snapshot ID")
    return f"AT (VERSION => {snapshot_id})"


def read_events(con, stream, generation, snapshot_id=None):
    """Read one bounded generation, in physical delivery order."""
    rows = con.execute(f"""
        SELECT {COLUMNS} FROM {TABLE} {snapshot_clause(snapshot_id)}
        WHERE stream_id = ? AND generation_id = ?
        ORDER BY delivery_seq LIMIT {MAX_DELIVERIES + 1}
    """, [stream, generation]).fetchall()
    if len(rows) > MAX_DELIVERIES:
        raise ContractError("stored delivery count exceeds bound")
    return rows


def decode_events(rows):
    """Check that the stored relational projection matches the canonical bytes."""
    deliveries = []
    for row in rows:
        [delivery] = read_deliveries(BytesIO(row[-1].encode("utf-8")))
        if row != event_row(row[2], delivery):
            raise ContractError("stored Bronze projection disagrees with canonical delivery")
        deliveries.append(delivery)
    return deliveries


def batch_receipt(con, generation, batch_id):
    rows = con.execute("""
        SELECT snapshot_id, commit_extra_info
        FROM ducklake_snapshots('lake')
        WHERE author = ? AND commit_message = ?
        LIMIT 2
    """, [AUTHOR, f"{generation}/{batch_id}"]).fetchall()
    if len(rows) > 1:
        raise ContractError("multiple snapshots claim the same Bronze batch")
    if rows:
        snapshot_id, extra = rows[0]
        return dict(json.loads(extra), snapshot_id=snapshot_id)
    return None


def append_batch(con, *, catalog_id, scenario, batch_id, deliveries):
    """Validate and append one batch, or return the verified receipt for an exact retry.

    Use a single designated fixture writer. An intentional duplicate delivery
    uses a different batch ID and new delivery numbers with the original event IDs.
    """
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,63}", batch_id):
        raise ContractError("invalid batch ID")
    if not 1 <= len(deliveries) <= MAX_DELIVERIES:
        raise ContractError("batch delivery count exceeds bound or batch is empty")

    manifest = load_manifest()
    stream = manifest["stream_id"]
    generation = manifest["scenarios"][scenario]["generation_id"]
    current = read_events(con, stream, generation)
    stored = decode_events(current)
    # For a retry, allow the same physical ordinals for validation below.
    existing = batch_receipt(con, generation, batch_id)
    verification_view = deliveries if existing else [*stored, *deliveries]
    verify(verification_view, scenario=scenario, catalog_id=catalog_id, snapshot_id=0,
           manifest=manifest)
    incoming = [record["delivery_seq"] for record in deliveries]
    if incoming != list(range(incoming[0], incoming[0] + len(incoming))):
        raise ContractError("delivery numbers must be contiguous and in append order within a batch")

    rows = [event_row(batch_id, record) for record in deliveries]
    lineage = {
        "catalog_id": catalog_id, "contract_version": 1, "scenario": scenario,
        "stream_id": stream, "generation_id": generation, "batch_id": batch_id,
        "first_delivery_seq": incoming[0], "last_delivery_seq": incoming[-1],
        "delivery_count": len(rows), "delivery_sha256": digest(deliveries),
        "event_sha256": digest({key: value for key, value in record.items() if key != "delivery_seq"}
                               for record in deliveries),
    }
    if existing:
        snapshot_id = existing["snapshot_id"]
        historical = read_events(con, stream, generation, snapshot_id)
        if (existing != dict(lineage, snapshot_id=snapshot_id)
                or [row for row in historical if row[2] == batch_id] != rows
                or [row for row in current if row[2] == batch_id] != rows):
            raise ContractError("committed Bronze batch disagrees with retry")
        return existing

    if any(row[2] == batch_id for row in current):
        raise ContractError("stored Bronze batch has no retained receipt")
    seqs = [record["delivery_seq"] for record in stored]
    if seqs + incoming != list(range(1, len(stored) + len(rows) + 1)):
        raise ContractError("delivery numbers must continue the generation's physical append order")

    placeholders = ", ".join(["(?, ?, ?, ?, ?, ?, ?, ?)"] * len(rows))
    with transaction(con):
        con.execute(f"INSERT INTO {TABLE} ({COLUMNS}) VALUES {placeholders}",
                    [value for row in rows for value in row])
        con.execute("CALL lake.set_commit_message(?, ?, extra_info => ?)",
                    [AUTHOR, f"{generation}/{batch_id}", json.dumps(lineage, sort_keys=True)])
    [(snapshot_id,)] = con.execute("FROM lake.last_committed_snapshot()").fetchall()
    return dict(lineage, snapshot_id=snapshot_id)
