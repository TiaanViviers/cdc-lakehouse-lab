"""Exercise the Phase 4 contract on Bronze views and independently observe outputs."""

import hashlib
import json
import os
import subprocess
import sys
import unittest
from dataclasses import replace

from scripts.bronze.contract import ContractError, MAX_DELIVERIES, load_manifest
from scripts.bronze.generate import delivery_batches
from scripts.bronze.verify import Cut, verify
from tests.bronze_fixture_oracle import LEGACY_SCHEDULE, sha
from tests.materialization_oracle import (
    CHECKPOINT_NAMES, FIXTURES, RELATIONS, compare_output, digest_entries, expected_prefix,
    expected_rows, verify_cut,
)

CATALOG = "offline-fixture"
REPORT = "gold_reporting.customer_revenue"
ANALYTICS = "gold_analytics.customer_payment_features"


def frozen(scenario, sequence, snapshot):
    return Cut(CATALOG, snapshot, **expected_prefix(scenario, sequence))


def fixture_outputs(checkpoint):
    """Calculate observed derived values from certified rows for the offline cross-check."""
    actual = {f"silver.{name}": checkpoint[name]
              for name in ("customers", "orders", "order_items", "payments")}
    orders = {row["order_id"]: row for row in checkpoint["orders"]}
    lines = [
        dict(item, customer_id=orders[item["order_id"]]["customer_id"],
             line_total_cents=item["quantity"] * item["unit_cents"])
        for item in checkpoint["order_items"]
    ]
    actual["silver.order_lines"] = lines
    actual[REPORT], actual[ANALYTICS] = [], []
    for customer in checkpoint["customers"]:
        customer_id = customer["customer_id"]
        customer_orders = [order for order in orders.values() if order["customer_id"] == customer_id]
        order_ids = {order["order_id"] for order in customer_orders}
        items = [item for item in lines if item["customer_id"] == customer_id]
        payments = [payment for payment in checkpoint["payments"] if payment["order_id"] in order_ids]
        reporting_inputs = [customer, *customer_orders, *items]
        analytics_inputs = [customer, *customer_orders, *payments]
        actual[REPORT].append(dict(
            customer_id=customer_id, order_count=len(order_ids),
            item_total_cents=sum(row["line_total_cents"] for row in items),
            source_updated_at=max(row["updated_at"] for row in reporting_inputs),
        ))
        actual[ANALYTICS].append(dict(
            customer_id=customer_id, payment_count=len(payments),
            paid_cents=sum(row["amount_cents"] for row in payments),
            source_updated_at=max(row["updated_at"] for row in analytics_inputs),
        ))
    return actual


class MaterializationOracleTests(unittest.TestCase):
    def assert_outputs(self, scenario, sequence, checkpoint):
        actual = fixture_outputs(checkpoint)
        self.assertEqual(actual.keys(), RELATIONS.keys())
        for relation, rows in actual.items():
            self.assertEqual(compare_output(scenario, sequence, relation, reversed(rows)), [])
            column_names = {name for name, _ in RELATIONS[relation]["columns"]}
            self.assertTrue(all(row.keys() == column_names for row in rows))

    def test_every_physical_boundary_and_isolated_s04(self):
        for scenario in CHECKPOINT_NAMES:
            view = []
            batches = list(delivery_batches(scenario))
            if scenario == "legacy":
                self.assertEqual([name for name, _ in batches], [name for name, _ in LEGACY_SCHEDULE])
                sequences = (0, 1, 2, 3, 3, 3, 3, 5, 6, 6)
            else:
                sequences = tuple(range(len(CHECKPOINT_NAMES[scenario])))
            for view_id, ((batch_id, deliveries), sequence) in enumerate(
                zip(batches, sequences, strict=True), start=1
            ):
                with self.subTest(scenario=scenario, batch=batch_id, sequence=sequence):
                    view.extend(deliveries)
                    cut = frozen(scenario, sequence, view_id)
                    result = verify_cut(reversed(view), cut, catalog_id=CATALOG, snapshot_id=view_id)
                    self.assert_outputs(scenario, sequence, result.checkpoint)
                    if scenario == "legacy" and view_id == 8:
                        s04 = [dict(row, delivery_seq=position) for position, row in enumerate(
                            (row for row in view if row["transaction_seq"] <= 4), start=1
                        )]
                        isolated = verify_cut(s04, frozen("legacy", 4, 7),
                                              catalog_id=CATALOG, snapshot_id=7)
                        self.assert_outputs("legacy", 4, isolated.checkpoint)
                        self.assertEqual(
                            [row["item_total_cents"] for row in fixture_outputs(isolated.checkpoint)[REPORT]],
                            [1300, 500],
                        )

    def test_schema_freezes_source_columns_keys_and_integer_widths(self):
        source_types = {"int": "INTEGER", "text": "VARCHAR", "utc_us": "TIMESTAMPTZ"}
        for table, contract in load_manifest()["relations"].items():
            replica = RELATIONS[f"silver.{table}"]
            self.assertEqual([replica["key"]], contract["key"])
            self.assertEqual(dict(replica["columns"]), {
                column: source_types[kind] for column, kind in contract["schema_versions"]["1"].items()
            })

    def test_digest_register_and_fresh_process_reproducibility(self):
        register = (FIXTURES / "digests.jsonl").read_bytes()
        first, second = (
            subprocess.check_output([sys.executable, "-m", "tests.materialization_oracle", "digests"],
                                    env=dict(os.environ, PYTHONHASHSEED=seed))
            for seed in ("0", "919")
        )
        self.assertEqual(first, second)
        self.assertEqual(first, register)
        self.assertEqual(len(first.splitlines()), 28)
        self.assertEqual(hashlib.sha256(b"").hexdigest(),
                         json.loads(first.splitlines()[-1])["relation_sha256"]["silver.payments"])
        entries = list(digest_entries())
        s04 = next(entry for entry in entries if
                   (entry["generation_id"], entry["transaction_seq"]) == ("v1-seed42-legacy", 4))
        b_abort_s04 = next(entry for entry in entries if
                           (entry["generation_id"], entry["transaction_seq"]) == ("v1-seed42-s05-b-abort", 4))
        self.assertNotEqual(s04["prefix_sha256"], b_abort_s04["prefix_sha256"])
        self.assertEqual(s04["output_sha256"], b_abort_s04["output_sha256"])

    def test_reject_missing_duplicate_wrong_and_extra_values(self):
        rows = expected_rows("legacy", 4)[REPORT]
        for actual, expected_message in (
            (rows[1:], "missing key customer_id=1"),
            ([*rows, rows[0]], "duplicate actual key customer_id=1"),
            ([dict(rows[0], item_total_cents=1301), rows[1]], "expected 1300, got 1301"),
            ([dict(rows[0], item_total_cents=1300.0), rows[1]], "expected 1300, got 1300.0"),
            ([dict(rows[0], source_updated_at=None), rows[1]], "got None"),
            ([dict(rows[0], generated_at="2026-01-01T00:04:00Z"), rows[1]], "generated_at: extra column"),
        ):
            with self.subTest(expected_message=expected_message):
                self.assertIn(expected_message, "\n".join(compare_output("legacy", 4, REPORT, actual)))
        with self.assertRaisesRegex(ContractError, "unknown materialization output relation"):
            compare_output("legacy", 4, "silver.unexpected", [])
        with self.assertRaisesRegex(ContractError, "row count exceeds fixture bound"):
            compare_output("legacy", 4, REPORT, [rows[0]] * (MAX_DELIVERIES + 1))

    def test_reject_payment_join_that_multiplies_reporting_revenue(self):
        rows = expected_rows("legacy", 6)
        orders = {order["order_id"]: order["customer_id"] for order in rows["silver.orders"]}
        # Reproduce a join of order lines and payments at customer grain. Keep
        # both report keys and the correct DISTINCT order count to isolate revenue.
        bad_reports = [
            dict(report, item_total_cents=sum(
                line["line_total_cents"]
                for line in rows["silver.order_lines"]
                for payment in rows["silver.payments"]
                if line["customer_id"] == orders[payment["order_id"]] == report["customer_id"]
            ))
            for report in rows[REPORT]
        ]
        self.assertEqual([row["item_total_cents"] for row in bad_reports], [3200, 500])
        self.assertEqual(compare_output("legacy", 6, REPORT, bad_reports),
                         [f"{REPORT}: unequal customer_id=1 item_total_cents: expected 1600, got 3200"])

    def test_reject_invalid_tuples_and_incorrect_snapshot_contents(self):
        batches = list(delivery_batches("legacy"))
        held = [row for _, batch in batches[:6] for row in batch]
        cut = frozen("legacy", 3, 6)
        cases = (
            (None, "invalid frozen cut identity"),
            (replace(cut, catalog_id="different"), "catalog or snapshot"),
            (replace(cut, snapshot_id=True), "invalid frozen cut identity"),
            (replace(cut, snapshot_id=7), "catalog or snapshot"),
            (replace(cut, stream_id="different"), "stream or generation"),
            (replace(cut, generation_id="different"), "stream or generation"),
            (frozen("repeated-key", 3, 6), "stream or generation mismatch"),
            (replace(cut, transaction_seq=True), "unknown materialization fixture prefix"),
            (replace(cut, transaction_seq=32), "unknown materialization fixture prefix"),
            (replace(cut, prefix_sha256="0" * 64), "independent fixture prefix"),
            (frozen("legacy", 5, 6), "does not certify the frozen cut"),
        )
        for candidate, error in cases:
            with self.subTest(cut=candidate), self.assertRaisesRegex(ContractError, error):
                verify_cut(held, candidate, catalog_id=CATALOG, snapshot_id=6)
        with self.assertRaisesRegex(ContractError, "baseline missing rows"):
            verify_cut(held[1:], cut, catalog_id=CATALOG, snapshot_id=6)
        later = [row for _, batch in batches for row in batch]
        with self.assertRaisesRegex(ContractError, "does not certify the frozen cut"):
            verify_cut(later, cut, catalog_id=CATALOG, snapshot_id=6)

    def test_reject_conflicting_deliveries_and_unknown_bronze_schemas_above_gap(self):
        batches = list(delivery_batches("legacy"))
        held = [row for _, batch in batches[:6] for row in batch]
        cut = frozen("legacy", 3, 6)
        marker, order = batches[4][1]
        for original, updates, error in (
            (marker, {"expected_count": 4}, "conflicting delivery"),
            (order, {"after": dict(order["after"], status="open")}, "conflicting delivery"),
            (order, {"row_schema_version": 2}, "unknown row schema version"),
            (order, {"contract_version": 2}, "unknown contract version"),
        ):
            with self.subTest(error=error), self.assertRaisesRegex(ContractError, error):
                candidate = (held + [dict(original, delivery_seq=128, **updates)]
                             if error == "conflicting delivery"
                             else [dict(row, **updates) if row == original else row for row in held])
                verify_cut(candidate, cut, catalog_id=CATALOG, snapshot_id=6)

    def test_reject_self_consistent_history_outside_published_fixture(self):
        batches = list(delivery_batches("legacy"))
        view = [row for _, batch in batches[:8] for row in batch]
        change, marker = batches[8][1]
        changed = dict(change, after=dict(change["after"], amount_cents=201))
        marker = dict(marker, payload_sha256=sha([{key: value for key, value in changed.items()
                                                  if key != "delivery_seq"}]))
        view.extend([changed, marker])
        altered = verify(view, scenario="legacy", catalog_id=CATALOG, snapshot_id=9)
        self.assertEqual(altered.cut.transaction_seq, 6)
        with self.assertRaisesRegex(ContractError, "independent fixture prefix"):
            verify_cut(view, altered.cut, catalog_id=CATALOG, snapshot_id=9)
        with self.assertRaisesRegex(ContractError, "does not certify the frozen cut"):
            verify_cut(view, frozen("legacy", 6, 9), catalog_id=CATALOG, snapshot_id=9)
