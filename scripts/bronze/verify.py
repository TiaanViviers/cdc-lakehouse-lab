"""Independently certify and reconstruct one bounded Bronze delivery view."""

import argparse
import re
import sys
from collections import Counter
from dataclasses import asdict, dataclass, field
from datetime import datetime

from .contract import (
    MAX_DELIVERIES, MAX_DELIVERY_SEQ, MAX_GROUP_ROWS, MAX_RECORD_BYTES,
    MAX_TRANSACTION_SEQ, ContractError, canonical_line, digest, load_manifest,
    read_deliveries, record_id,
)

COMMON = {"contract_version", "stream_id", "generation_id", "record_kind", "event_id",
          "transaction_seq"}
ROW = {"source_schema", "source_table", "key", "row_schema_version", "after"}
TRANSACTION = {"transaction_id"}
MARKER = {"expected_count", "payload_sha256"}
FIELDS = {
    "baseline": COMMON | ROW | {"baseline_ordinal"},
    "baseline_complete": COMMON | MARKER | {"relation_counts"},
    "change": COMMON | ROW | TRANSACTION | {"event_seq", "operation", "before"},
    "transaction_complete": COMMON | TRANSACTION | MARKER,
}
UTC_US = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}\.[0-9]{6}Z")
SHA256 = re.compile(r"[0-9a-f]{64}")


@dataclass(frozen=True)
class Cut:
    catalog_id: str
    snapshot_id: int
    stream_id: str
    generation_id: str
    transaction_seq: int
    prefix_sha256: str


@dataclass(frozen=True)
class Verification:
    cut: Cut | None
    ordered_records: tuple
    checkpoint: dict | None
    delivery_count: int
    unique_record_count: int
    held_reason: str


@dataclass
class Group:
    rows: dict = field(default_factory=dict)
    marker: dict | None = None

    def complete(self, label):
        if self.marker is None:
            return False
        count = self.marker["expected_count"]
        if any(ordinal > count for ordinal in self.rows):
            raise ContractError(f"{label}: ordinal exceeds marker count")
        if len(self.rows) != count:
            return False
        if digest(self.ordered_rows()) != self.marker["payload_sha256"]:
            raise ContractError(f"{label}: payload digest mismatch")
        return True

    def ordered_rows(self):
        return [self.rows[ordinal] for ordinal in sorted(self.rows)]

    def ordered_records(self):
        return [*self.ordered_rows(), self.marker]


def bounded_int(value, minimum, maximum, label):
    if type(value) is not int or not minimum <= value <= maximum:
        raise ContractError(f"invalid {label}: expected integer in [{minimum}, {maximum}]")
    return value


def matches_type(value, kind):
    if kind == "int":
        return type(value) is int and -(2**31) <= value < 2**31
    if kind == "text":
        return isinstance(value, str)
    if kind == "utc_us" and isinstance(value, str) and UTC_US.fullmatch(value):
        try:
            datetime.fromisoformat(value)
        except ValueError:
            return False
        return True
    return False


def validate_row(record, image, manifest):
    table = record["source_table"]
    if (record["source_schema"] != manifest["source_schema"] or
            not isinstance(table, str) or table not in manifest["relations"]):
        raise ContractError("unknown source relation")
    relation = manifest["relations"][table]
    version = record["row_schema_version"]
    if type(version) is not int or str(version) not in relation["schema_versions"]:
        raise ContractError("unknown row schema version")
    columns = relation["schema_versions"][str(version)]
    if not isinstance(image, dict) or image.keys() != columns.keys():
        raise ContractError(f"{table}: expected full row image")
    for name, kind in columns.items():
        if not matches_type(image[name], kind):
            raise ContractError(f"{table}.{name}: expected {kind}")
    for name, minimum in relation["minimums"].items():
        if image[name] < minimum:
            raise ContractError(f"{table}.{name}: expected at least {minimum}")
    for name, allowed in relation.get("allowed_values", {}).items():
        if image[name] not in allowed:
            raise ContractError(f"{table}.{name}: expected one of {', '.join(allowed)}")
    key = record["key"]
    key_columns = relation["key"]
    if (not isinstance(key, list) or len(key) != len(key_columns) or
            any(not matches_type(value, columns[name]) or value != image[name]
                for value, name in zip(key, key_columns, strict=True))):
        raise ContractError(f"{table}: key does not match row image")


def validate_record(record, manifest, generation):
    kind = record.get("record_kind")
    if not isinstance(kind, str) or kind not in FIELDS or record.keys() != FIELDS[kind]:
        raise ContractError("unknown record kind or unexpected record fields")
    version = record["contract_version"]
    if type(version) is not int or version != manifest["contract_version"]:
        raise ContractError("unknown contract version")
    stream = manifest["stream_id"]
    if record["stream_id"] != stream or record["generation_id"] != generation:
        raise ContractError("stream or generation mismatch")

    sequence = bounded_int(record["transaction_seq"], 0, MAX_TRANSACTION_SEQ, "transaction sequence")
    if kind in ("baseline", "baseline_complete"):
        if sequence != 0:
            raise ContractError("baseline must use sequence 0")
    elif sequence == 0 or record["transaction_id"] != record_id(
        stream, generation, "transaction", sequence
    ):
        raise ContractError("invalid transaction identity")

    position = (sequence,)
    ordinal = None
    if kind == "baseline":
        ordinal = bounded_int(record["baseline_ordinal"], 1, MAX_GROUP_ROWS, "baseline ordinal")
        position = (ordinal,)
        validate_row(record, record["after"], manifest)
    elif kind == "change":
        ordinal = bounded_int(record["event_seq"], 1, MAX_GROUP_ROWS, "event ordinal")
        position = (sequence, ordinal)
        before, after = record["before"], record["after"]
        images = (before is not None, after is not None)
        operation = record["operation"]
        if (operation, images) not in (
            ("insert", (False, True)), ("update", (True, True)), ("delete", (True, False)),
        ):
            raise ContractError("operation/image mismatch")
        for image in (before, after):
            if image is not None:
                validate_row(record, image, manifest)
        if operation == "update":
            for column in manifest["immutable_columns"]:
                if before[column] != after[column]:
                    raise ContractError(f"{record['source_table']}.{column}: immutable column changed")
    else:
        if kind == "baseline_complete":
            position = ()
        bounded_int(record["expected_count"], 0 if sequence == 0 else 1,
                    MAX_GROUP_ROWS, "marker count")
        checksum = record["payload_sha256"]
        if not isinstance(checksum, str) or not SHA256.fullmatch(checksum):
            raise ContractError("invalid marker digest")
    if record["event_id"] != record_id(stream, generation, kind, *position):
        raise ContractError("invalid event identity")
    return sequence, ordinal


def collect(deliveries, manifest, generation):
    groups = {}
    delivery_seqs = set()
    logical_records = {}
    for index, delivery in enumerate(deliveries, start=1):
        if index > MAX_DELIVERIES:
            raise ContractError("delivery count exceeds bound")
        if not isinstance(delivery, dict):
            raise ContractError("expected a delivery object")
        try:
            if len(canonical_line(delivery)) > MAX_RECORD_BYTES:
                raise ContractError("record exceeds byte bound")
        except (TypeError, ValueError, UnicodeError, RecursionError) as error:
            raise ContractError(str(error)) from error
        delivery_seq = bounded_int(delivery.get("delivery_seq"), 1, MAX_DELIVERY_SEQ, "delivery sequence")
        if delivery_seq in delivery_seqs:
            raise ContractError("duplicate delivery sequence")
        delivery_seqs.add(delivery_seq)
        record = {name: value for name, value in delivery.items() if name != "delivery_seq"}
        sequence, ordinal = validate_record(record, manifest, generation)
        event_id = record["event_id"]
        if event_id in logical_records:
            if canonical_line(record) != canonical_line(logical_records[event_id]):
                raise ContractError(f"conflicting delivery for {event_id}")
            continue
        logical_records[event_id] = record
        group = groups.setdefault(sequence, Group())
        if ordinal is None:
            group.marker = record
        else:
            group.rows[ordinal] = record
    return groups, len(delivery_seqs), len(logical_records)


def validate_baseline(group, manifest, scenario):
    spec = manifest["scenarios"][scenario]
    profile = manifest["baseline_profiles"][spec["baseline_profile"]]
    counts = profile["relation_counts"]
    total = profile["expected_count"]
    actual = Counter(row["source_table"] for row in group.rows.values())
    if (any(actual[table] > count for table, count in counts.items()) or
            any(ordinal > total for ordinal in group.rows)):
        raise ContractError("baseline rows exceed manifest coverage")
    if group.marker is not None:
        marker = group.marker
        expected_digest = spec["baseline_sha256"]
        if (marker["expected_count"] != total or
                canonical_line(marker["relation_counts"]) != canonical_line(counts) or
                marker["payload_sha256"] != expected_digest):
            raise ContractError("baseline marker disagrees with manifest")
    return group.complete("baseline")


def validate_checkpoint(state, manifest, sequence):
    """Check cross-row constraints once the full baseline or transaction is applied."""
    boundary = "baseline" if sequence == 0 else f"transaction {sequence}"
    for table, relation in manifest["relations"].items():
        rows = state[table].values()
        for columns in relation["unique"]:
            seen = set()
            for row in rows:
                value = tuple(row[column] for column in columns)
                if value in seen:
                    raise ContractError(f"{boundary}: {table}: duplicate unique key "
                                        f"({', '.join(columns)})={value!r}")
                seen.add(value)
        for column, target in relation.get("foreign_keys", {}).items():
            for row in rows:
                if (row[column],) not in state[target]:
                    raise ContractError(f"{boundary}: {table}.{column}={row[column]} "
                                        f"references an absent row in {target}")


def reconstruct(records, manifest):
    """Fold the certified event order and validate every complete boundary."""
    state = {table: {} for table in manifest["relation_order"]}
    for record in records:
        kind = record["record_kind"]
        if kind in ("baseline_complete", "transaction_complete"):
            validate_checkpoint(state, manifest, record["transaction_seq"])
            continue
        table = record["source_table"]
        key = tuple(record["key"])
        rows = state[table]
        if rows.get(key) != record.get("before"):
            raise ContractError(f"{table} {key}: before image disagrees with prefix state")
        if record["after"] is None:
            del rows[key]
        else:
            rows[key] = record["after"]

    reports = {
        row["customer_id"]: dict(customer_id=row["customer_id"], order_count=0, item_total_cents=0)
        for row in state["customers"].values()
    }
    orders = {}
    for row in state["orders"].values():
        customer_id = row["customer_id"]
        orders[row["order_id"]] = customer_id
        reports[customer_id]["order_count"] += 1
    for row in state["order_items"].values():
        order_id = row["order_id"]
        reports[orders[order_id]]["item_total_cents"] += row["quantity"] * row["unit_cents"]

    checkpoint = {table: [rows[key].copy() for key in sorted(rows)] for table, rows in state.items()}
    checkpoint["report"] = [reports[key] for key in sorted(reports)]
    return checkpoint


def verify(deliveries, *, scenario, catalog_id, snapshot_id, manifest=None):
    """Read a single caller-selected view and bind the complete prefix to its identity."""
    if not isinstance(catalog_id, str) or not catalog_id or type(snapshot_id) is not int or snapshot_id < 0:
        raise ContractError("expected a catalog identity and nonnegative snapshot ID")
    manifest = load_manifest() if manifest is None else manifest
    generation = manifest["scenarios"][scenario]["generation_id"]
    groups, delivery_count, unique_count = collect(deliveries, manifest, generation)
    baseline = groups.get(0, Group())
    baseline_complete = validate_baseline(baseline, manifest, scenario)
    # Check corruption in every available group, including groups above a gap.
    complete = {sequence for sequence, group in groups.items()
                if sequence > 0 and group.complete(f"transaction {sequence}")}
    if not baseline_complete:
        reason = "baseline missing marker" if baseline.marker is None else "baseline missing rows"
        return Verification(None, (), None, delivery_count, unique_count, reason)

    sequence = 0
    ordered = baseline.ordered_records()
    while sequence + 1 in complete:
        sequence += 1
        ordered.extend(groups[sequence].ordered_records())
    pending = sequence + 1
    if pending in groups:
        reason = f"transaction {pending} missing " + (
            "marker" if groups[pending].marker is None else "rows"
        )
    elif any(later > pending for later in groups):
        reason = f"transaction {pending} missing"
    else:
        reason = "end of available prefix"
    checkpoint = reconstruct(ordered, manifest)
    cut = Cut(catalog_id, snapshot_id, manifest["stream_id"], generation, sequence, digest(ordered))
    return Verification(cut, tuple(ordered), checkpoint,
                        delivery_count, unique_count, reason)


def main():
    manifest = load_manifest()
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("scenario", choices=manifest["scenarios"])
    parser.add_argument("delivery_file", type=argparse.FileType("rb"))
    parser.add_argument("--catalog-id", required=True)
    parser.add_argument("--snapshot-id", required=True, type=int)
    args = parser.parse_args()
    try:
        with args.delivery_file as source:
            result = verify(read_deliveries(source), scenario=args.scenario, catalog_id=args.catalog_id,
                            snapshot_id=args.snapshot_id, manifest=manifest)
        sys.stdout.buffer.write(canonical_line(asdict(result)))
    except ContractError as error:
        parser.exit(1, f"Bronze contract violation: {error}\n")


if __name__ == "__main__":
    main()
