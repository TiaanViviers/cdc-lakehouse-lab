# Proposed synthetic Bronze ingestion contract v1

Phase 3 exercises a deterministic, transport-independent contract using the [generic relational workload](synthetic-workload.md) and the existing [independent fixture oracle](../tests/fixture_oracle.py). Phase 4 owns production of materialized Silver from this contract. A small offline reconstruction check in Phase 3 validates the fixture only. The generator can derive changes from the existing scenario definitions without a live source database.

## Logical records and identity

Every record carries `contract_version=1`, a stable synthetic `stream_id` and a `generation_id` identifying one baseline and subsequent history. Replaying the same published fixture keeps these identities. A new baseline starts a new generation. Canonical payload encoding uses the fixture field types, integer cents, normalized UTC timestamps at microsecond precision and explicit null values. The fixture manifest identifies the scenario revision, keys, supported schema versions and all scoped relations. Use SHA-256 of the canonical UTF-8 JSON Lines in declared logical order, with sorted object fields, no extra whitespace and one trailing newline per record. A marker hashes its row/change records, excluding itself and delivery metadata. The prefix digest groups the baseline and each ordered transaction with their markers.

| Record | Required information |
| --- | --- |
| Baseline row | `event_id`, `record_kind=baseline`, source schema/table, key, row schema version, full `after` image and stable baseline ordinal. Baseline rows share one generation and use boundary sequence 0. |
| Baseline completion | Stable marker ID, scoped relation counts including zero-row relations, expected total and the canonical ordered payload digest. |
| Change | `event_id`, `record_kind=change`, source schema/table, key, row schema version, operation `insert`, `update` or `delete`, nullable `before` and `after`, `transaction_id`, positive `transaction_seq` and one-based `event_seq` within the transaction. |
| Transaction completion | Stable marker ID, transaction identity and sequence, expected number of scoped change records and canonical ordered payload digest. May arrive ahead of constituent changes in a fault fixture. |

Keys are ordered typed tuples using fields in the manifest. The fixture supplies full available images. An insert has no before image, a delete retains the key and before image with no after image, and an update carries both images. Distinguish missing images from nullable fields inside a row. Key changes, DDL, truncation, mixed schema versions within an operation and transaction schema evolution are excluded in v1. Unknown versions fail validation. Baseline is a fixture boundary. Positive transaction sequences are dense in fixture commit order across scoped, committed transactions. Aborted writes emit no canonical changes or completion marker and consume no sequence. Synthetic sequence numbers have no PostgreSQL WAL meaning.

Build the stable IDs from the unambiguous tuple of stream, generation, kind and baseline ordinal or transaction sequence and event ordinal; marker kind distinguishes completion from row events. Transaction IDs are stable within a generation and map one-to-one to transaction sequences. Identical redeliveries keep the event ID and canonical payload. Where a delivery test retains copies, record an independent deterministic delivery sequence, outside the logical event identity. Exact duplicates contribute once to a complete prefix. A repeated ID with differing content, marker disagreement, duplicate ordinal for distinct IDs, or unknown schema fails closed before accepting a cut over that input. Bronze retains accepted deliveries and their original values append-only.

## Cut and replay semantics

A candidate processing boundary is the tuple of catalog identity, retained DuckLake snapshot ID, stream, generation, highest certified contiguous transaction sequence and the evidence digest for that prefix. A baseline must match its manifest and completion marker before sequence 0 is eligible. For each subsequent transaction require its marker, every unique event from 1 through the advertised count, matching relation/schema constraints and a matching digest. Stop at the first gap or incomplete transaction even when later transactions are present. Obtain all evidence from the same retained snapshot. Exclude records after the certified sequence from that run. For replay, consult the recorded tuple and read its exact snapshot. A catalog commit makes records durable and visible at a lake boundary. Source completeness is a separate assertion derived from the fixture contract. Pin relevant snapshots for the replay window or declare that replay unavailable if the required history expired.

The Phase 3 loader appends logical rows using embedded DuckDB and DuckLake SQL. DuckLake writes the data and snapshot metadata. Fixture correctness and storage checks can use predeclared bounded batches that split a transaction. The loader reports the batch identity, delivery range, canonical digest and committed snapshot. For an unknown write outcome, inspect the committed fixture, then fail closed on conflicting data or append an identifiable duplicate delivery and prove the same logical prefix. Use a single designated fixture loader in M3. Concurrent writer tests use separate controlled tables.

Phase 4 consumes the normalized tables and cut tuple without transport knowledge. It will experiment with atomically publishing related Silver updates and the processing checkpoint, then independently verify Gold derived from that Silver version. Documented Debezium PostgreSQL envelopes carry source and operation fields, optional before/after data and optional transaction metadata, including within-transaction order and an END count. Those concepts informed v1. Mapping snapshot coverage, identity, ordered transaction completion, offsets, tombstones and durability across real transport boundaries requires separate research. [Debezium PostgreSQL connector 3.4](https://debezium.io/documentation/reference/3.4/connectors/postgresql.html)

## Phase 3 acceptance cases

- Reconstruct the exact S00 rows and both aggregate reports from baseline; detect a missing baseline row and absent completion.
- Verify ordered S01 insert, S02 update and S03 delete. Include repeated changes to one key with distinct ordinals in one transaction as a supplemental fixture and assert every event plus exact final values.
- Confirm all parts of S04 together in the logical reconstruction after the marker. Check S04 rollback exclusion and S05 A-before-B intermediate state, including B-abort. Reuse checked-in expectations and independently declare expectations for supplemental cases.
- Duplicate a row and a marker, then compare exact logical output and physical deliveries. Inject conflicting duplicates, wrong count/digest, missing ordinal, missing marker, an early marker and a later complete transaction beyond a gap. Confirm that a held prefix advances only after the missing evidence arrives.
- Replay the delivery schedule from fresh state and compare manifest identities, payload digests, event order, exact keyed rows and reports. Compare one old and one new retained snapshot using an independent process. Snapshot IDs are local to their catalog.

## Bounded offline fixture interface

Issue 3.3 implements the fixture producer and independent reader in
[`scripts/bronze`](../scripts/bronze). The [manifest](../scripts/bronze/manifest.json)
fixes the workload revision, generation per published scenario, ordered relation scope,
key columns, supported row schemas, business constraints, baseline coverage and
baseline payload digests. V1 business fields are non-null in the scoped schema.
Absent operation images are JSON `null`. The source schema is `fixture` and the
legacy scenario uses seed 42.

- Run `python3 -m scripts.bronze.generate legacy` for physical deliveries in append order.
  Other scenarios are `s04-rollback`, `s05-b-abort`, `repeated-key` and `zero-payments`.
  Python callers can use `generate.delivery_batches(scenario)` to obtain the named
  append batches; each item is a pair of the batch name and a list of deliveries.
- Each line is compact UTF-8 JSON with sorted keys, literal Unicode and a single LF.
  IDs are strings containing the compact JSON encoding of the identity tuple.
  Baseline row positions contain the baseline ordinal. The baseline marker position
  is empty. A change position contains the transaction sequence followed by the event
  ordinal. Transaction and transaction marker positions contain the transaction sequence.
  The final prefix digest hashes the baseline rows by ordinal followed by their marker,
  then each certified transaction's changes by ordinal followed by its marker. All
  logical digests omit `delivery_seq`.
- To certify one exported view, call `verify.verify(deliveries, scenario=...,
  catalog_id=..., snapshot_id=...)` or use `python3 -m scripts.bronze.verify SCENARIO FILE
  --catalog-id ID --snapshot-id N`. The caller supplies the catalog identity and data
  from the specific snapshot. The reader accepts unordered deliveries with unique
  positive delivery numbers. It returns the cut, ordered logical prefix, reconstructed
  rows and both customers' report rows, plus physical/unique counts and a reason for
  stopping. A missing baseline returns a null cut. A missing transaction or ordinal
  holds the previous cut. A malformed record, contradictory evidence or a digest
  mismatch in a complete group raises a contract error even above a gap. A larger
  plausible transaction count holds the prefix until there is evidence for every ordinal.
  Row images must satisfy the manifest's types, numeric bounds and allowed values.
  Updates preserve immutable columns. The reader verifies natural-key uniqueness and
  foreign-key references at the baseline and each complete transaction in the prefix
  before returning a cut.
- The input contract allows at most 128 deliveries of 4,096 bytes each, including LF
  (512 KiB of JSONL), sequences 0–32, at most 32 row records per group and delivery
  numbers 1–1,024. These are fixed lab fixture bounds. Verification runs with the
  standard library and no services.

See the [offline observations and reproduction commands](experiments/EXP-027-bronze-fixture.md).

## DuckLake append and read interface

Open a guarded connection with the [standalone catalog client](standalone-catalog.md).
The designated writer calls `scripts.bronze.load.initialize(con)` to provision
`lake.bronze.events`, then calls `append_batch(con, catalog_id=..., scenario=...,
batch_id=..., deliveries=...)` with a bounded batch and the verified catalog
UUID. The [guest scenario](../tests/integration/bronze-loader/run.sh) loads the
reviewed batches from `delivery_batches`.

The table stores one row per physical delivery. The columns
`stream_id`, `generation_id`, `delivery_seq`, `event_id`, `transaction_seq`
and `record_kind` are relational projections of `delivery_jsonl`, the full
canonical UTF-8 record including its trailing LF. `batch_id` attributes each
row to its load. This preserves complete images, typed keys, marker fields,
and the distinction between an absent field and an explicit JSON null.
Order by `delivery_seq` within a stream and generation. The loader requires
consecutive physical delivery numbers starting at 1 for each generation.
The fixture's logical ordinals can still arrive out of order or be missing.

Each batch commits in one DuckLake transaction. The commit uses author
`bronze-loader`, message `<generation_id>/<batch_id>`, and a JSON
`commit_extra_info` receipt with the catalog UUID, contract version, scenario,
stream, generation, batch ID, inclusive delivery range, count and two digests.
`delivery_sha256` hashes complete canonical JSONL in delivery order.
`event_sha256` hashes the same batch in delivery order with `delivery_seq` omitted.
The certified prefix digest still uses the logical order defined above.
Join the receipt to its snapshot ID through `ducklake_snapshots('lake')`.
Retain the batch snapshots for as long as their receipts and cuts are needed.

After an unknown commit outcome, reconnect to the same catalog UUID and resubmit
the original batch ID and delivery numbers. The loader compares the existing
receipt and exact rows at both its retained snapshot and the current view.
An exact retry returns the original receipt. If neither the receipt nor its
rows exist, the loader can append the original batch after validation. A
disagreement between the receipt and rows, or a conflicting retry, fails closed.
A deliberate duplicate delivery uses a new batch ID and new physical delivery
numbers while retaining its logical event IDs and values.

Independent readers use a guarded reader session and `read_events` with the
intended stream, generation and numeric snapshot. Supply the same catalog UUID
and snapshot ID to the v1 verifier after decoding the rows. Keep catalog and
object retention aligned through the declared replay window. The ticket
procedure and measured cut evidence are in [EXP-029](experiments/EXP-029-bronze-loader.md).
