"""Compare the emitted wire records and cuts with independently declared expectations."""

import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile
import unittest
from dataclasses import asdict
from io import BytesIO
from pathlib import Path

from scripts.bronze.contract import ContractError, load_manifest, read_deliveries
from scripts.bronze.generate import delivery_batches
from scripts.bronze.verify import verify
from tests.fixture_oracle import PRIMARY_KEYS, compare_checkpoint, load_expectations

ROOT = Path(__file__).resolve().parents[2]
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


class BronzeFixtureTests(unittest.TestCase):
    def certify(self, records, scenario="legacy", snapshot=1, catalog="offline-fixture"):
        return verify(records, scenario=scenario, catalog_id=catalog, snapshot_id=snapshot)

    def compare(self, result, checkpoint):
        self.assertIsNotNone(result.cut)
        self.compare_rows(result.checkpoint, checkpoint)

    def compare_rows(self, rows_by_table, checkpoint):
        actual = {
            table: [{name: value.removesuffix(".000000Z") + "Z"
                     if name.endswith("_at") and value.endswith(".000000Z") else value
                     for name, value in row.items()} for row in rows]
            for table, rows in rows_by_table.items()
        }
        self.assertEqual(compare_checkpoint(CHECKPOINTS[checkpoint], actual), [])

    def legacy_records(self):
        return [record for _, batch in delivery_batches("legacy") for record in batch]

    def test_exact_legacy_schedule_events_and_all_checkpoints(self):
        groups = dict(expected_groups("legacy"))
        order, item, payment, marker = groups["S04"]
        expected_batches = dict(groups, **{
            "S04-early-marker": [marker, order], "S05-A-ahead-of-gap": groups["S05-A"],
            "S04-late-payment": [payment], "S04-completed": [item], "S06-replay": groups["S04"],
        })
        phases = {"S00": 0, "S01": 1, "S02": 2, "S03": 3, "S05-A": 5, "S05": 6, "S06": 6}
        view = []
        batches = list(delivery_batches("legacy"))
        self.assertEqual([name for name, _ in batches], [name for name, _ in LEGACY_SCHEDULE])
        for snapshot, ((name, batch), (_, checkpoint)) in enumerate(zip(batches, LEGACY_SCHEDULE), 1):
            with self.subTest(batch=name):
                self.assertEqual(jsonl(batch), jsonl(
                    dict(record, delivery_seq=number)
                    for number, record in enumerate(expected_batches[name], len(view) + 1)
                ))
                view.extend(batch)
                sequence = phases[checkpoint]
                ordered = [record for group in list(groups.values())[:sequence + 1] for record in group]
                result = self.certify(reversed(view), snapshot=snapshot)
                self.assertEqual(result.cut.transaction_seq, sequence)
                self.assertEqual(result.cut.prefix_sha256, sha(ordered))
                self.assertEqual(jsonl(result.ordered_records), jsonl(ordered))
                self.assertEqual(result.delivery_count, len(view))
                self.compare(result, checkpoint)
        self.assertEqual((result.delivery_count, result.unique_record_count), (26, 22))
        self.assertEqual(len({record["event_id"] for record in view[-4:]}), 4)

        s04 = self.certify(r for r in view if r["transaction_seq"] <= 4)
        self.assertEqual(s04.cut.transaction_seq, 4)
        self.compare(s04, "S04")

    def test_supplemental_scenarios_check_exact_events_and_rows(self):
        for scenario in COMMITS.keys() - {"legacy"}:
            batches = list(delivery_batches(scenario))
            groups = dict(expected_groups(scenario))
            self.assertEqual([name for name, _ in batches], list(groups))
            physical = []
            logical = []
            for snapshot, (name, batch) in enumerate(batches, start=1):
                with self.subTest(scenario=scenario, batch=name):
                    physical.extend(batch)
                    logical.extend(groups[name])
                    self.assertEqual(jsonl(physical), jsonl(
                        dict(record, delivery_seq=number)
                        for number, record in enumerate(logical, start=1)
                    ))
                    result = self.certify(physical, scenario, snapshot)
                    self.assertEqual(result.cut.transaction_seq, snapshot - 1)
                    self.assertEqual(result.cut.prefix_sha256, sha(logical))
                    self.assertEqual(jsonl(result.ordered_records), jsonl(logical))
                    checkpoint = name if name != "S05-B" else "S05"
                    if scenario == "s04-rollback" and name.startswith("S05-"):
                        checkpoint = f"S04-rollback-after-{name[-1]}"
                    if scenario == "zero-payments":
                        checkpoint = "zero-payments"
                    self.compare(result, checkpoint)

    def test_no_cut_without_complete_baseline(self):
        records = self.legacy_records()
        for omitted, reason in [(1, "baseline missing rows"), (8, "baseline missing marker")]:
            with self.subTest(omitted=omitted):
                result = self.certify(r for r in records if r["delivery_seq"] != omitted)
                self.assertEqual(result.held_reason, reason)
                self.assertIsNone(result.cut)
                self.assertIsNone(result.checkpoint)
                self.assertEqual(result.ordered_records, ())

    def test_incomplete_s04_holds_before_later_complete_transactions(self):
        records = self.legacy_records()
        cases = [
            (lambda r: r["record_kind"] == "transaction_complete", "marker"),
            (lambda r: r.get("event_seq") == 2, "rows"),
            (lambda r: True, ""),
        ]
        for omitted, missing in cases:
            with self.subTest(missing=missing):
                result = self.certify(
                    r for r in records if r["transaction_seq"] != 4 or not omitted(r)
                )
                self.assertEqual(result.held_reason, f"transaction 4 missing {missing}".rstrip())
                self.assertEqual(result.cut.transaction_seq, 3)
                self.compare(result, "S03")
        result = self.certify(records)
        self.assertEqual(result.cut.transaction_seq, 6)
        self.compare(result, "S06")

    def test_conflicting_duplicate_row_or_marker_fails_closed(self):
        records = self.legacy_records()[:16]  # S04 lacks ordinals 2 and 3 here.
        for original, fields in (
            (records[14], {"expected_count": 2}),
            (records[15], {"after": dict(records[15]["after"], status="open")}),
        ):
            with self.subTest(kind=original["record_kind"]):
                retry = dict(original, **fields, delivery_seq=100)
                with self.assertRaisesRegex(ContractError, "conflicting delivery"):
                    self.certify([*records, retry])

    def test_corrupt_records_and_impossible_marker_counts_reject(self):
        records = self.legacy_records()[:22]  # Before the exact S06 duplicates.
        for index, fields, reason in (
            (7, {"relation_counts": {"customers": 2}}, "baseline marker disagrees"),
            (7, {"payload_sha256": "0" * 64}, "baseline marker disagrees"),
            (0, {"contract_version": True}, "unknown contract version"),
            (0, {"row_schema_version": 2}, "unknown row schema version"),
            (0, {"source_table": "scenario_receipts"}, "unknown source relation"),
            (0, {"generation_id": "another"}, "stream or generation mismatch"),
            (8, {"transaction_id": identity("legacy", "transaction", 2)}, "invalid transaction identity"),
            (8, {"event_id": "alias"}, "invalid event identity"),
            (8, {"before": {}}, "operation/image mismatch"),
            (8, {"key": [True]}, "key does not match row image"),
            (8, {"after": dict(records[8]["after"], updated_at="2026-01-01T00:01:00Z")},
             "expected utc_us"),
            (9, {"event_id": "another-marker"}, "invalid event identity"),
            (14, {"payload_sha256": "garbage"}, "invalid marker digest"),
            (14, {"payload_sha256": "0" * 64}, "transaction 4: payload digest mismatch"),
            (14, {"expected_count": 2}, "ordinal exceeds marker count"),
        ):
            with self.subTest(index=index, fields=fields):
                mutated = records.copy()
                mutated[index] = dict(mutated[index], **fields)
                with self.assertRaisesRegex(ContractError, reason):
                    self.certify(mutated)
        mutated = records.copy()
        mutated[14] = dict(mutated[14], expected_count=4)
        result = self.certify(mutated)
        self.assertEqual(result.cut.transaction_seq, 3)
        self.assertEqual(result.held_reason, "transaction 4 missing rows")
        self.compare(result, "S03")

    def test_reissued_ordinal_and_corrupt_later_group_reject_even_above_gap(self):
        records = self.legacy_records()[:18]
        order = records[15]
        alias = dict(order, event_id=identity("legacy", "change", 4, 2), delivery_seq=100)
        with self.assertRaisesRegex(ContractError, "invalid event identity"):
            self.certify([*records, alias])
        records[-1] = dict(records[-1], payload_sha256="0" * 64)
        with self.assertRaisesRegex(ContractError, "transaction 5: payload digest mismatch"):
            self.certify(records)

    def test_repeated_key_requires_original_order_and_predecessor_images(self):
        records = [record for _, batch in delivery_batches("repeated-key") for record in batch]
        first, second, marker = records[-3:]
        swapped = [
            dict(second, event_seq=1, event_id=first["event_id"]),
            dict(first, event_seq=2, event_id=second["event_id"]),
        ]
        with self.assertRaisesRegex(ContractError, "transaction 7: payload digest mismatch"):
            self.certify([*records[:-3], *swapped, marker], "repeated-key")
        checksum = sha([{k: v for k, v in row.items() if k != "delivery_seq"} for row in swapped])
        with self.assertRaisesRegex(ContractError, "before image disagrees"):
            self.certify([*records[:-3], *swapped, dict(marker, payload_sha256=checksum)],
                         "repeated-key")

    def certify_with_matching_digests(self, groups):
        logical = []
        for group in groups:
            *rows, marker = group
            logical.extend([*rows, dict(marker, payload_sha256=sha(rows))])
        return self.certify(dict(record, delivery_seq=number)
                            for number, record in enumerate(logical, start=1))

    def test_matching_digests_do_not_certify_invalid_row_values(self):
        cases = [
            ("S01", 0, "after", {"item_id": 0}, [0], "order_items.item_id: expected at least 1"),
            ("S01", 0, "after", {"line_no": 0}, None, "order_items.line_no: expected at least 1"),
            ("S01", 0, "after", {"quantity": 0}, None, "order_items.quantity: expected at least 1"),
            ("S01", 0, "after", {"unit_cents": -1}, None, "order_items.unit_cents: expected at least 0"),
            ("S02", 0, "before", {"quantity": 0}, None, "order_items.quantity: expected at least 1"),
            ("S02", 0, "after", {"created_at": "2026-01-01T00:01:00.000000Z"}, None,
             "order_items.created_at: immutable column changed"),
            ("S04", 0, "after", {"status": "cancelled"}, None, "orders.status: expected one of open, paid"),
            ("S04", 2, "after", {"amount_cents": -1}, None, "payments.amount_cents: expected at least 0"),
        ]
        for step, index, image_field, fields, key, reason in cases:
            with self.subTest(step=step, image=image_field, fields=fields):
                groups = dict(expected_groups("legacy"))
                event = groups[step][index]
                event[image_field] = dict(event[image_field], **fields)
                if key is not None:
                    event["key"] = key
                with self.assertRaisesRegex(ContractError, re.escape(reason)):
                    self.certify_with_matching_digests(groups.values())

    def test_matching_digests_do_not_certify_invalid_relations(self):
        cases = [
            (0, {"order_ref": "O10"}, "orders: duplicate unique key (order_ref)=('O10',)"),
            (0, {"customer_id": 999}, "orders.customer_id=999 references an absent row in customers"),
            (2, {"payment_ref": "P301"}, "payments: duplicate unique key (payment_ref)=('P301',)"),
            (2, {"order_id": 999}, "payments.order_id=999 references an absent row in orders"),
        ]
        for index, fields, reason in cases:
            with self.subTest(fields=fields):
                groups = dict(expected_groups("legacy"))
                event = groups["S04"][index]
                event["after"] = dict(event["after"], **fields)
                with self.assertRaisesRegex(ContractError, re.escape(f"transaction 4: {reason}")):
                    self.certify_with_matching_digests(groups.values())

    def test_matching_manifest_and_marker_still_require_valid_baseline_relations(self):
        _, baseline = next(expected_groups("legacy"))
        baseline[1]["after"]["code"] = "C1"
        checksum = sha(baseline[:-1])
        baseline[-1]["payload_sha256"] = checksum
        manifest = load_manifest()
        manifest["scenarios"]["legacy"]["baseline_sha256"] = checksum
        deliveries = [dict(record, delivery_seq=number)
                      for number, record in enumerate(baseline, start=1)]
        with self.assertRaisesRegex(ContractError, r"baseline: customers: duplicate unique key"):
            verify(deliveries, scenario="legacy", catalog_id="offline-fixture", snapshot_id=1,
                   manifest=manifest)

    def test_later_delete_cannot_hide_an_invalid_committed_checkpoint(self):
        # S03 removes the invalid S01 item with the exact predecessor image.
        # After S03, the final business checkpoint would match the oracle again.
        cases = [
            ({"order_id": 999}, "order_items.order_id=999 references an absent row in orders"),
            ({"line_no": 1}, "order_items: duplicate unique key (order_id, line_no)=(10, 1)"),
        ]
        for fields, reason in cases:
            with self.subTest(fields=fields):
                groups = dict(expected_groups("legacy"))
                inserted = dict(groups["S01"][0]["after"], **fields)
                groups["S01"][0]["after"] = inserted
                groups["S03"][0]["before"] = inserted
                with self.assertRaisesRegex(ContractError, re.escape(f"transaction 1: {reason}")):
                    self.certify_with_matching_digests(groups.values())

    def test_input_bounds_and_ambiguous_json(self):
        for data, reason in (
            (b'{"a":1,"a":2}\n', "duplicate JSON field"),
            (b'{"a": 1}\n', "expected canonical JSONL"),
            (b'{"a":1}', "expected canonical JSONL"),
            (b'{"a":NaN}\n', "Out of range float"),
            (b"x" * 4097, "record exceeds byte bound"),
            (b"{}\n" * 129, "delivery count exceeds bound"),
        ):
            with self.subTest(reason=reason):
                with self.assertRaisesRegex(ContractError, reason):
                    list(read_deliveries(BytesIO(data)))
        row = self.legacy_records()[0]
        with self.assertRaisesRegex(ContractError, "duplicate delivery sequence"):
            self.certify([row, row])
        with self.assertRaisesRegex(ContractError, "invalid transaction sequence"):
            self.certify([dict(row, transaction_seq=33)])
        with self.assertRaisesRegex(ContractError, "delivery count exceeds bound"):
            self.certify(dict(row, delivery_seq=number) for number in range(1, 130))

    def run_module(self, module, *args, seed="0"):
        return subprocess.run(
            [sys.executable, "-m", f"scripts.bronze.{module}", *args], cwd=ROOT,
            env=os.environ | {"PYTHONHASHSEED": seed}, timeout=10, check=True, capture_output=True,
        ).stdout

    def test_cli_bytes_repeat_across_fresh_processes_and_match_scenario_digests(self):
        hashes = json.loads((FIXTURES / "sha256.json").read_text())
        self.assertEqual(hashes.keys(), COMMITS.keys())
        for scenario, expected in hashes.items():
            with self.subTest(scenario=scenario):
                first = self.run_module("generate", scenario)
                second = self.run_module("generate", scenario, seed="919")
                self.assertEqual(first, second)
                self.assertEqual(hashlib.sha256(first).hexdigest(), expected["deliveries"])
                result = self.certify(read_deliveries(BytesIO(first)), scenario)
                self.assertEqual(result.cut.prefix_sha256, expected["final_prefix"])

    def test_independent_process_replay_of_exact_old_and_new_local_views(self):
        records = self.legacy_records()
        with tempfile.TemporaryDirectory() as directory:
            old_path = Path(directory) / "old.jsonl"
            new_path = Path(directory) / "new.jsonl"
            old_path.write_bytes(jsonl(records[:18]))
            new_path.write_bytes(self.run_module("generate", "legacy"))

            def observe(path, cut):
                return self.run_module("verify", "legacy", str(path),
                                       "--catalog-id", cut.catalog_id,
                                       "--snapshot-id", str(cut.snapshot_id))

            old_cut = self.certify(records[:18], snapshot=6).cut
            new_cut = self.certify(records, snapshot=10).cut
            old = observe(old_path, old_cut)
            new = observe(new_path, new_cut)
            self.assertEqual(observe(old_path, old_cut), old)
            self.assertEqual(observe(new_path, new_cut), new)
            for observed, cut, checkpoint in ((old, old_cut, "S03"), (new, new_cut, "S06")):
                result = json.loads(observed)
                self.assertEqual(result["cut"], asdict(cut))
                independently_expected = list(dict(expected_groups("legacy")).values())
                ordered = [row for group in independently_expected[:cut.transaction_seq + 1]
                           for row in group]
                self.assertEqual(jsonl(result["ordered_records"]), jsonl(ordered))
                self.compare_rows(result["checkpoint"], checkpoint)

            self.assertNotEqual(json.loads(observe(new_path, old_cut))["cut"], asdict(old_cut))
            self.assertNotEqual(self.certify(records, snapshot=10, catalog="different").cut, new_cut)


if __name__ == "__main__":
    unittest.main()
