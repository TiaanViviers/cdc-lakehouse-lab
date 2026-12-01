"""Emit and check exact Phase 4 v1 fixture rows independently of transformation SQL."""

import argparse
import json
import sys
from itertools import islice
from pathlib import Path

from scripts.bronze.contract import ContractError, MAX_DELIVERIES, read_deliveries
from scripts.bronze.verify import Cut, verify
from tests.bronze_fixture_oracle import CHECKPOINTS, TABLES, expected_groups, jsonl, sha, wire_row
from tests.fixture_oracle import compare_rows

FIXTURES = Path(__file__).with_name("fixtures") / "materialization_v1"
SCHEMA = json.loads((FIXTURES / "schema.json").read_text(encoding="utf-8"))
VERSION = SCHEMA["oracle_version"]
RELATIONS = SCHEMA["relations"]
DERIVED = json.loads((FIXTURES / "derived.json").read_text(encoding="utf-8"))
STREAM = "synthetic-relational-v1"

# Sequence indexes are logical commits. Held and duplicate deliveries reuse their
# certified sequence. S06 has the same rows and sequence as S05.
LEGACY = ("S00", "S01", "S02", "S03", "S04", "S05-A", "S05")
CHECKPOINT_NAMES = {
    "legacy": LEGACY,
    "s04-rollback": (*LEGACY[:4], "S04-rollback-after-A", "S04-rollback-after-B"),
    "s05-b-abort": LEGACY[:-1],
    "repeated-key": (*LEGACY, "repeated-key"),
    "zero-payments": ("zero-payments",),
}
GENERATIONS = {f"v1-seed42-{scenario}": scenario for scenario in CHECKPOINT_NAMES}


def checkpoint_name(scenario, sequence):
    checkpoints = CHECKPOINT_NAMES.get(scenario, ())
    if type(sequence) is not int or not 0 <= sequence < len(checkpoints):
        raise ContractError(f"unknown materialization fixture prefix {scenario!r}/{sequence!r}")
    return checkpoints[sequence]


def expected_prefix(scenario, sequence):
    checkpoint_name(scenario, sequence)
    groups = islice(expected_groups(scenario), sequence + 1)
    return dict(stream_id=STREAM, generation_id=f"v1-seed42-{scenario}", transaction_seq=sequence,
                prefix_sha256=sha(record for _, group in groups for record in group))


def verify_cut(deliveries, frozen_cut, *, catalog_id, snapshot_id):
    """Check a frozen cut against one view read under its observed lake identity."""
    if (not isinstance(frozen_cut, Cut)
            or not isinstance(frozen_cut.catalog_id, str) or not frozen_cut.catalog_id
            or type(frozen_cut.snapshot_id) is not int or frozen_cut.snapshot_id < 0):
        raise ContractError("invalid frozen cut identity")
    if type(snapshot_id) is not int or (frozen_cut.catalog_id, frozen_cut.snapshot_id) != (
        catalog_id, snapshot_id
    ):
        raise ContractError("frozen cut catalog or snapshot disagrees with the observed view")
    generation = frozen_cut.generation_id
    if frozen_cut.stream_id != STREAM or not isinstance(generation, str) or generation not in GENERATIONS:
        raise ContractError("unsupported frozen cut stream or generation")
    scenario = GENERATIONS[generation]
    prefix = expected_prefix(scenario, frozen_cut.transaction_seq)
    if frozen_cut.prefix_sha256 != prefix["prefix_sha256"]:
        raise ContractError("frozen cut digest disagrees with the independent fixture prefix")

    result = verify(deliveries, scenario=scenario, catalog_id=catalog_id, snapshot_id=snapshot_id)
    if result.cut != frozen_cut:
        raise ContractError(f"observed Bronze view does not certify the frozen cut: {result.held_reason}")
    return result


def fixture_minute(minute):
    # The independent v1 checkpoints use this UTC clock, including the baseline.
    return f"2026-01-01T00:{minute:02d}:00.000000Z"


def expected_rows(scenario, sequence):
    """Read exact expectations from literal fixtures without consuming Bronze events."""
    name = checkpoint_name(scenario, sequence)
    checkpoint = CHECKPOINTS[name]
    derived = DERIVED[name]
    result = {
        f"silver.{table}": [wire_row(row) for row in checkpoint[table]] for table in TABLES
    }
    items = {row["item_id"]: row for row in result["silver.order_items"]}
    result["silver.order_lines"] = [
        dict(items[item_id], customer_id=customer_id, line_total_cents=cents)
        for item_id, customer_id, cents in derived["order_lines"]
    ]
    result["gold_reporting.customer_revenue"] = [
        dict(report, source_updated_at=fixture_minute(minute))
        for report, minute in zip(checkpoint["report"], derived["report_updated_minute"], strict=True)
    ]
    result["gold_analytics.customer_payment_features"] = [
        dict(customer_id=customer_id, payment_count=count, paid_cents=cents,
             source_updated_at=fixture_minute(minute))
        for customer_id, count, cents, minute in derived["payment_features"]
    ]
    return {
        relation: sorted(rows, key=lambda row: row[RELATIONS[relation]["key"]])
        for relation, rows in result.items()
    }


def compare_output(scenario, sequence, relation, actual_rows):
    """Return exact keyed row differences for one published output relation."""
    if relation not in RELATIONS:
        raise ContractError(f"unknown materialization output relation {relation!r}")
    actual = list(islice(actual_rows, MAX_DELIVERIES + 1))
    if len(actual) > MAX_DELIVERIES:
        raise ContractError(f"{relation}: output row count exceeds fixture bound")
    if any(not isinstance(row, dict) for row in actual):
        raise ContractError(f"{relation}: expected row objects")
    expected = expected_rows(scenario, sequence)[relation]
    return compare_rows(relation, RELATIONS[relation]["key"], expected, actual)


def digest_entry(scenario, sequence, rows):
    return dict(
        oracle_version=VERSION,
        **expected_prefix(scenario, sequence),
        relation_sha256={relation: sha(records) for relation, records in rows.items()},
        output_sha256=sha([rows]),
    )


def digest_entries():
    for scenario, names in CHECKPOINT_NAMES.items():
        for sequence in range(len(names)):
            yield digest_entry(scenario, sequence, expected_rows(scenario, sequence))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("digests", help="emit the v1 digest register as JSONL")
    for name in ("expected", "compare"):
        command = commands.add_parser(name)
        command.add_argument("scenario", choices=CHECKPOINT_NAMES)
        command.add_argument("sequence", type=int)
    commands.choices["compare"].add_argument("relation", choices=RELATIONS)
    commands.choices["compare"].add_argument("rows", type=Path, help="canonical JSONL export")
    args = parser.parse_args()
    try:
        if args.command == "digests":
            sys.stdout.buffer.write(jsonl(digest_entries()))
        elif args.command == "expected":
            rows = expected_rows(args.scenario, args.sequence)
            entry = digest_entry(args.scenario, args.sequence, rows)
            sys.stdout.buffer.write(jsonl([dict(entry, rows=rows)]))
        else:
            with args.rows.open("rb") as source:
                differences = compare_output(args.scenario, args.sequence, args.relation,
                                             read_deliveries(source))
            if differences:
                parser.exit(1, "\n".join(differences) + "\n")
            print(f"{args.relation}: exact match")
    except (ContractError, OSError) as error:
        parser.exit(1, f"{error}\n")


if __name__ == "__main__":
    main()
