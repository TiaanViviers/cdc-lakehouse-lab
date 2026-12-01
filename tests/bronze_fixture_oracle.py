"""Independent Bronze fixture expectations from literal checkpoints and event membership."""

import hashlib
import json
from pathlib import Path

from tests.fixture_oracle import PRIMARY_KEYS, load_expectations

ROOT = Path(__file__).resolve().parents[1]
FIXTURES = ROOT / "tests" / "fixtures" / "bronze_v1"
SUPPLEMENTAL = json.loads((FIXTURES / "supplemental.json").read_text())
CHECKPOINTS = load_expectations()
for name, supplemental in SUPPLEMENTAL.items():
    CHECKPOINTS[name] = CHECKPOINTS[supplemental["legacy_checkpoint"]] | supplemental["replacements"]
TABLES = ("customers", "orders", "order_items", "payments")

# Explicit event membership and order. Values come from literal oracle rows.
CHANGES = {
    "S01": [("insert", "order_items", 102, None, "S01")],
    "S02": [("update", "order_items", 101, "S01", "S02")],
    "S03": [("delete", "order_items", 102, "S02", None)],
    "S04": [
        ("insert", "orders", 30, None, "S04"),
        ("insert", "order_items", 301, None, "S04"),
        ("insert", "payments", 302, None, "S04"),
    ],
    "S05-A": [("update", "order_items", 101, "S04", "S05-A")],
    "S05-B": [("insert", "payments", 303, None, "S05")],
    "repeated-key": [
        ("update", "order_items", 101, "S06", "repeated-key-intermediate"),
        ("update", "order_items", 101, "repeated-key-intermediate", "repeated-key"),
    ],
}
COMMITS = {
    "legacy": ("S01", "S02", "S03", "S04", "S05-A", "S05-B"),
    "s04-rollback": ("S01", "S02", "S03", "S05-A", "S05-B"),
    "s05-b-abort": ("S01", "S02", "S03", "S04", "S05-A"),
    "repeated-key": ("S01", "S02", "S03", "S04", "S05-A", "S05-B", "repeated-key"),
    "zero-payments": (),
}
LEGACY_SCHEDULE = (
    ("S00", "S00"), ("S01", "S01"), ("S02", "S02"), ("S03", "S03"),
    ("S04-early-marker", "S03"), ("S05-A-ahead-of-gap", "S03"),
    ("S04-late-payment", "S03"), ("S04-completed", "S05-A"),
    ("S05-B", "S05"), ("S06-replay", "S06"),
)


def jsonl(records):
    # Separate encoding from the producer and certifier so the wire check can catch either.
    return b"".join(
        (json.dumps(record, ensure_ascii=False, sort_keys=True, separators=(",", ":")) + "\n")
        .encode("utf-8")
        for record in records
    )


def sha(records):
    return hashlib.sha256(jsonl(records)).hexdigest()


def wire_row(row):
    return {name: value.replace("Z", ".000000Z") if name.endswith("_at") else value
            for name, value in row.items()}


def image(checkpoint, table, key):
    if checkpoint is None:
        return None
    if checkpoint == "repeated-key-intermediate":
        return wire_row(SUPPLEMENTAL["repeated-key"]["intermediate_row"])
    return wire_row(next(row for row in CHECKPOINTS[checkpoint][table]
                         if row[PRIMARY_KEYS[table]] == key))


def identity(scenario, kind, *position):
    return json.dumps(["synthetic-relational-v1", f"v1-seed42-{scenario}", kind, *position],
                      separators=(",", ":"))


def expected_groups(scenario):
    def event(kind, seq, position, **payload):
        return dict(contract_version=1, stream_id="synthetic-relational-v1",
                    generation_id=f"v1-seed42-{scenario}", record_kind=kind,
                    event_id=identity(scenario, kind, *position), transaction_seq=seq, **payload)

    baseline_step = "zero-payments" if scenario == "zero-payments" else "S00"
    counts = {table: len(CHECKPOINTS[baseline_step][table]) for table in TABLES}
    rows = []
    for table in TABLES:
        for row in CHECKPOINTS[baseline_step][table]:
            ordinal = len(rows) + 1
            rows.append(event("baseline", 0, (ordinal,), baseline_ordinal=ordinal,
                              source_schema="fixture", source_table=table,
                              key=[row[PRIMARY_KEYS[table]]], row_schema_version=1,
                              after=wire_row(row)))
    yield "S00", [*rows, event("baseline_complete", 0, (), relation_counts=counts,
                              expected_count=len(rows), payload_sha256=sha(rows))]
    for seq, name in enumerate(COMMITS[scenario], start=1):
        txn = identity(scenario, "transaction", seq)
        rows = [
            event("change", seq, (seq, ordinal), transaction_id=txn, event_seq=ordinal,
                  operation=op, source_schema="fixture", source_table=table,
                  key=[key], row_schema_version=1, before=image(before, table, key),
                  after=image(after, table, key))
            for ordinal, (op, table, key, before, after) in enumerate(CHANGES[name], start=1)
        ]
        yield name, [*rows, event("transaction_complete", seq, (seq,), transaction_id=txn,
                                 expected_count=len(rows), payload_sha256=sha(rows))]
