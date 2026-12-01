# Phase 4 materialization contract v1

Ticket 4.2 (#86) fixes the fixture inputs, output schemas and exact acceptance
rows for 4.3–4.9. The [schema register](../tests/fixtures/materialization_v1/schema.json)
defines relation names, column order, SQL types, keys and nullability. The
[digest register](../tests/fixtures/materialization_v1/digests.jsonl) covers all
28 logical prefixes across the five fixture generations.

## Input and lineage

Freeze the [Bronze v1 cut](bronze-ingestion-contract.md#cut-and-replay-semantics)
with these exact fields. Read deliveries from that retained snapshot under the
independently observed catalog UUID. An attempt must read the frozen version on
replay. A missing or expired version is a failed attempt.

| Field | Type and meaning |
| --- | --- |
| `catalog_id` | Catalog UUID string obtained from the guarded attachment. Offline probes use the synthetic label `offline-fixture`. |
| `snapshot_id` | Nonnegative integer DuckLake snapshot ID within that catalog. |
| `stream_id` | String `synthetic-relational-v1`. |
| `generation_id` | String `v1-seed42-<scenario>`, with the scenario from the approved fixture set. |
| `transaction_seq` | Nonnegative integer for the highest complete contiguous transaction, with baseline at 0. |
| `prefix_sha256` | Lowercase hex SHA-256 of the ordered logical Bronze prefix under the v1 encoding. |

Use `tests.materialization_oracle.verify_cut(deliveries, frozen_cut,
catalog_id=observed_uuid, snapshot_id=observed_version)` with a
`scripts.bronze.verify.Cut`. It compares the tuple to the observed view identity,
checks the logical prefix against the independent fixture, then runs the Bronze
v1 verifier on that view and requires an exact tuple match. It returns the
certified `ordered_records` for input checks. Guarded catalog attachment and
retained-version reads supply the observed identity. A syntax-valid tuple with
a digest from a different fixture history fails certification.

Apply baseline rows in baseline ordinal order. For a full rebuild, apply
subsequent transactions in increasing sequence and their changes in increasing
event ordinal. For an incremental advance, require both accepted cuts from the
same catalog, stream and generation, validate the prior published checkpoint,
and process sequences in `(predecessor.transaction_seq, input.transaction_seq]`.
Reject divergent prefixes or regressions. A later snapshot may certify the same
sequence and digest after partial delivery or replay. That case leaves the
logical publication unchanged. A complete transaction above a gap waits for the
missing sequence. Retain the input and published versions for the declared
retry window.

Carry lineage in the checkpoint and publication records alongside the output
rows. Silver binds the full Bronze tuple, `oracle_version` (integer 1), immutable
`transform_revision` and resulting `silver_snapshot_id`. Each Gold domain
binds the same Bronze tuple, the exact `silver_snapshot_id` it read, its own
immutable `transform_revision`, `oracle_version` and resulting
`gold_snapshot_id`. Snapshot IDs are integer versions in the catalog identified
by the tuple. Transform revisions identify the executed implementation and are
required strings. The lake commit receipt can supply a resulting snapshot
identity. Runtime tickets own the receipt storage and attempt identifiers and
must verify that a reader can resolve the values at the named versions. A
cross-domain release would require a separate consistency check.

## Outputs

All IDs and source numeric fields are signed 32-bit `INTEGER`. Counts,
calculated cents and sums are signed 64-bit `BIGINT`; cast before multiplication
and fail publication if a result cannot fit. Preserve source strings verbatim.
The fixture has no nullable output column. Read timestamps as UTC
`TIMESTAMPTZ` at microsecond precision. Export exactly
`YYYY-MM-DDTHH:MM:SS.ffffffZ`. Use source values even when rebuilding or retrying.

| Relation | Grain and rule |
| --- | --- |
| `silver.customers` | One row per current `customer_id`, with all source v1 columns. |
| `silver.orders` | One row per current `order_id`, with all source v1 columns. |
| `silver.order_items` | One row per current `item_id`, with all source v1 columns. |
| `silver.payments` | One row per current `payment_id`, with all source v1 columns. |
| `silver.order_lines` | One row per current item, with all item fields plus its order's `customer_id` and `line_total_cents = quantity × unit_cents`. Preserve both item timestamps. |
| `gold_reporting.customer_revenue` | One row per current customer. Count distinct current orders in any status and sum their current line totals. A customer without orders or lines receives zero for the corresponding measure. `source_updated_at` is the latest `updated_at` among the customer, their orders and their surviving lines. Payments do not contribute. |
| `gold_analytics.customer_payment_features` | One row per current customer. Assign each current payment through its order, count payment rows and sum `amount_cents`. A customer with no payments receives two zeros. `source_updated_at` is the latest `updated_at` among the customer, their orders and their payments. |

Deletes remove rows from the affected replica and any derived current-state
relation. Gold timestamps describe the surviving source rows used in the result.
They can stay the same or decrease after a delete. Use certified lineage for
progress and a separately measured observation clock for freshness.

## Compare a retained output

A cold reader should independently read the entire declared relation at its named
output version, preserving all observed keys, columns, values and duplicates.
Check SQL column types against the schema register before exporting. The JSON
encoding uses the same integer representation for `INTEGER` and `BIGINT`.

```sh
python3 -m tests.materialization_oracle expected legacy 4
python3 -m tests.materialization_oracle compare legacy 4 \
  gold_reporting.customer_revenue observed-report.jsonl
```

`expected` emits one canonical JSONL object with the full seven-relation
`rows` mapping, certified logical input fields, and expected digests.
`compare` accepts a canonical JSONL file with one complete object per observed
row and exits 1 for any difference. An empty relation uses an empty file. It
compares by exact key, value and type in either input order. Use
`compare_output(scenario, sequence, relation, actual_rows)` in Python to get a
list of differences. The verifier accepts at most 128 rows per relation, and
the file importer caps each row at 4,096 bytes including its LF. For a release
check, run the comparator for every declared relation in scope and verify its
lineage and SQL types. An exact data match alone cannot prove atomic publication.

## Canonical digests and fixture views

For each relation hash the canonical rows in ascending numeric key order using
SHA-256 over UTF-8 JSONL. Sort object field names lexically, omit spaces, preserve
literal Unicode and finish each JSON object with one LF. Signed integers use
JSON integers. The empty relation hashes zero bytes. The `output_sha256` hashes
one canonical JSONL object mapping each fully qualified relation name to its
sorted row array. Keep this digest distinct from `prefix_sha256`, which hashes
Bronze logical records. The row digests exclude observed catalog/snapshot
identities and publication lineage so they compare across disposable runs.
The register itself is emitted by `python3 -m tests.materialization_oracle digests`
in scenario declaration order and increasing sequence within each scenario.

The [independent Phase 1 checkpoints](../tests/fixtures/v1/expected.json) and
[Phase 3 supplements](../tests/fixtures/bronze_v1/supplemental.json) supply
literal source images and reporting amounts. The
[Phase 4 fixture](../tests/fixtures/materialization_v1/derived.json) provides
the cleaned line expectations, source timestamp minutes and Analytics values.
The [independent Bronze event oracle](../tests/bronze_fixture_oracle.py) defines
logical membership and order from literal row images. Expected outputs and
prefixes can be regenerated without the Bronze generator or transformation SQL.

| Fixture view | Certified sequence | Notes |
| --- | ---: | --- |
| Legacy S00 baseline | 0 | First delivery batch. |
| Legacy held S03 | 3 | Batches 4–7. Batches 5–7 expose partial S04, including a full S05-A at batch 6. |
| Isolated S04 | 4 | In a fresh legacy catalog, stop at batch 8 after omitting the S05-A batch and renumbering physical delivery sequences. Alternatively use batch 5 of `s05-b-abort` for the same rows under that generation's Bronze digest. |
| Legacy post-gap | 5 | Batch 8 completes S04 and admits S05-A together. |
| Legacy final and S06 replay | 6 | Batches 9 and 10. Replay increases delivery count while keeping the certified sequence, prefix and all output digests. |
| S04 rollback final | 5 | Order 30, item 301 and payment 302 are absent. |
| S05-B abort final | 5 | Payment 303 is absent; order 30, item 301 and payment 302 are present. |
| Repeated key final | 7 | Both ordinal updates apply; item 101 ends at quantity 5. |
| Zero payments baseline | 0 | The payment replica is empty and both customers have zero payment count and cents. |

Batch numbers identify the offline delivery schedule. Runtime snapshots use the
actual lake IDs from receipts. [Observed results and reproduction](experiments/EXP-035-materialization-oracles.md)
