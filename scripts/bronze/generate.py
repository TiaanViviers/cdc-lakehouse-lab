"""Generate the checked-in workload as bounded synthetic Bronze deliveries."""

import argparse
import sys
from dataclasses import dataclass
from datetime import datetime

from scripts.source.workload import SEED, VERSION, fixture_time, insert_operations

from .contract import ContractError, canonical_line, digest, load_manifest, record_id


@dataclass(frozen=True)
class Transaction:
    name: str
    operations: list
    committed: bool = True


def utc_us(timestamp):
    return timestamp.isoformat(timespec="microseconds").replace("+00:00", "Z")


def updates_item(quantity, timestamp):
    return dict(op="update", table="order_items", key=(101,),
                values=dict(quantity=quantity, updated_at=utc_us(timestamp)))


def transactions(scenario):
    t05 = utc_us(fixture_time("S05"))
    yield Transaction("S01", insert_operations("S01"))
    yield Transaction("S02", [updates_item(3, fixture_time("S02"))])
    yield Transaction("S03", [dict(op="delete", table="order_items", key=(102,))])
    yield Transaction("S04", insert_operations("S04"), committed=scenario != "s04-rollback")
    yield Transaction("S05-A", [updates_item(4, fixture_time("S05"))])
    yield Transaction("S05-B", [
        dict(op="insert", table="payments",
             row=dict(payment_id=303, order_id=10, payment_ref="P303", amount_cents=200,
                      created_at=t05, updated_at=t05))
    ], committed=scenario != "s05-b-abort")
    if scenario == "repeated-key":
        timestamp = fixture_time("S07")
        yield Transaction("repeated-key", [updates_item(6, timestamp), updates_item(5, timestamp)])


def canonical_row(row):
    return dict(row, **{
        field: utc_us(datetime.fromisoformat(row[field]))
        for field in ("created_at", "updated_at")
    })


def logical_groups(scenario, manifest):
    """Return named groups of events followed by their respective markers."""
    revision = manifest["scenario_revision"]
    if (revision["fixture_version"], revision["seed"]) != (VERSION, SEED):
        raise ContractError("manifest does not match the source workload revision")
    stream = manifest["stream_id"]
    generation = manifest["scenarios"][scenario]["generation_id"]
    common = dict(contract_version=manifest["contract_version"], stream_id=stream,
                  generation_id=generation)
    tables = manifest["relations"]
    state = {table: {} for table in tables}

    def record(kind, *position, **fields):
        return dict(common, record_kind=kind, event_id=record_id(stream, generation, kind, *position),
                    **fields)

    def row_fields(table, key):
        return dict(source_schema=manifest["source_schema"], source_table=table,
                    key=list(key), row_schema_version=1)

    def key_of(table, row):
        return tuple(row[column] for column in tables[table]["key"])

    baseline = []
    for operation in insert_operations("S00"):
        table = operation["table"]
        if scenario == "zero-payments" and table == "payments":
            continue
        row = canonical_row(operation["row"])
        key = key_of(table, row)
        state[table][key] = row
        ordinal = len(baseline) + 1
        baseline.append(record("baseline", ordinal, transaction_seq=0, baseline_ordinal=ordinal,
                               after=row, **row_fields(table, key)))
    yield "S00", [*baseline, record(
        "baseline_complete", transaction_seq=0, expected_count=len(baseline),
        relation_counts={table: len(rows) for table, rows in state.items()},
        payload_sha256=digest(baseline),
    )]
    if scenario == "zero-payments":
        return

    sequence = 0
    for transaction in transactions(scenario):
        # Stage each operation on its private transaction state, including rollbacks.
        staged = {table: rows.copy() for table, rows in state.items()}
        events = []
        for ordinal, operation in enumerate(transaction.operations, start=1):
            table = operation["table"]
            rows = staged[table]
            op = operation["op"]
            if op == "insert":
                after = canonical_row(operation["row"])
                key = key_of(table, after)
                before = None
                rows[key] = after
            else:
                key = operation["key"]
                before = rows.pop(key)
                after = None
                if op == "update":
                    after = dict(before, **operation["values"])
                    rows[key] = after
            events.append(dict(operation=op, event_seq=ordinal, before=before, after=after,
                               **row_fields(table, key)))
        if not transaction.committed:
            continue
        state = staged
        sequence += 1
        identity = dict(transaction_seq=sequence,
                        transaction_id=record_id(stream, generation, "transaction", sequence))
        changes = [record("change", sequence, event["event_seq"], **identity, **event)
                   for event in events]
        yield transaction.name, [*changes, record(
            "transaction_complete", sequence, **identity, expected_count=len(changes),
            payload_sha256=digest(changes),
        )]


def delivery_batches(scenario, manifest=None):
    """Yield named append batches with deterministic physical delivery numbers."""
    manifest = load_manifest() if manifest is None else manifest
    groups = dict(logical_groups(scenario, manifest))
    if scenario == "legacy":
        order, item, payment, marker = groups["S04"]
        batches = [
            *((name, groups[name]) for name in ("S00", "S01", "S02", "S03")),
            ("S04-early-marker", [marker, order]),
            ("S05-A-ahead-of-gap", groups["S05-A"]),
            ("S04-late-payment", [payment]),
            ("S04-completed", [item]),
            ("S05-B", groups["S05-B"]),
            ("S06-replay", groups["S04"]),
        ]
    else:
        batches = groups.items()
    delivery_seq = 0
    for name, records in batches:
        deliveries = []
        for record in records:
            delivery_seq += 1
            deliveries.append(dict(record, delivery_seq=delivery_seq))
        yield name, deliveries


def main():
    manifest = load_manifest()
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("scenario", choices=manifest["scenarios"])
    args = parser.parse_args()
    for _, batch in delivery_batches(args.scenario, manifest):
        for record in batch:
            sys.stdout.buffer.write(canonical_line(record))


if __name__ == "__main__":
    main()
