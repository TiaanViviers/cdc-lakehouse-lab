# EXP-027 — Offline Bronze fixture records and complete cuts

- **Date** 2026-12-01
- **Research question IDs** R13, R32
- **Status** Passed for the bounded offline fixture
- **Operator** Codex
- **Branch and base** `feature/3.3-bronze-fixture` from `origin/main` at `003d935`
- **Software** CPython 3.12.3 (existing CI pin), GNU Make 4.3, Git 2.43.0, strace 6.8 for observation

## Hypothesis

Stable event identities and ordered completion digests suffice to reconstruct an exact
synthetic checkpoint from a bounded delivery view and to replay it without applying
duplicates or admitting an incomplete transaction.

## Preconditions

Use the [checked-in workload inputs](../../scripts/source/workload.py), v1 seed 42 and
the [schema and baseline manifest](../../scripts/bronze/manifest.json). The
[independent Phase 1 checkpoints](../../tests/fixtures/v1/expected.json) and
[literal supplemental expectations](../../tests/fixtures/bronze_v1/supplemental.json)
supply every expected row and both customers' aggregates. The tests declare event
order, keys and expected images separately from the generator.

**Verified documentation, 2026-12-01.** Checked the installed CPython 3.12.3
standard-library source and docstrings offline for JSON key sorting, compact
separators, literal Unicode and strict floating-point encoding, SHA-256 hashing,
and ISO 8601 formatting at microsecond precision. The experiment uses the existing
CI patch version and adds no dependencies. [CPython 3.12.3 JSON source](https://github.com/python/cpython/blob/v3.12.3/Lib/json/__init__.py) · [CPython 3.12.3 hashlib source](https://github.com/python/cpython/blob/v3.12.3/Lib/hashlib.py) · [CPython 3.12 datetime documentation](https://docs.python.org/3.12/library/datetime.html#datetime.datetime.isoformat)

**Decision.** Use bounded, deterministic JSONL delivery batches and one generation
per published case. Split S04 across batches with its marker first, deliver S05-A
before S04 finishes, and replay the three S04 changes and their marker after B.
Use local files for the old and new views. The [fixture interface](../bronze-ingestion-contract.md#bounded-offline-fixture-interface)
records the data-size bounds and digest rules.

## Procedure

1. Run the repository and offline checks from the worktree.

   ```sh
   python3 --version
   make help check BASE=origin/main
   sh tests/repository-checks.sh
   make test-unit
   ```

2. Generate and compare two fresh processes. Export the old local view after the
   sixth batch (18 deliveries) and certify both exact views from separate processes.

   ```sh
   bronze_scratch=$(mktemp -d)
   PYTHONHASHSEED=0 python3 -m scripts.bronze.generate legacy > "$bronze_scratch/new.jsonl"
   PYTHONHASHSEED=919 python3 -m scripts.bronze.generate legacy > "$bronze_scratch/replay.jsonl"
   cmp "$bronze_scratch/new.jsonl" "$bronze_scratch/replay.jsonl"
   sha256sum "$bronze_scratch/new.jsonl"
   head -n 18 "$bronze_scratch/new.jsonl" > "$bronze_scratch/old.jsonl"
   python3 -m scripts.bronze.verify legacy "$bronze_scratch/old.jsonl" \
     --catalog-id offline-fixture --snapshot-id 6
   python3 -m scripts.bronze.verify legacy "$bronze_scratch/new.jsonl" \
     --catalog-id offline-fixture --snapshot-id 10
   ```

3. Observe network use on the focused suite and every child process.

   ```sh
   strace -f -qq -e trace=network -e signal=none -o "$bronze_scratch/network.trace" \
     python3 -m unittest tests.unit.test_bronze_fixture -q
   wc -l "$bronze_scratch/network.trace"
   ```

## Expected results

Canonical delivery bytes repeat under distinct Python hash seeds. Independently
declared logical records match byte for byte in event order, regardless of delivery
order. Every S00–S06 checkpoint and supplemental case matches in both directions
by key, field and exact report values. Positive transaction sequences remain dense
after an abort. Missing evidence holds the cut at the preceding complete transaction.
Malformed or contradictory evidence rejects the view. Replaying the
recorded old and new views reproduces the cut tuples, ordered records and checkpoints.

## Actual observations

Repository checks and their regression script passed. The offline unit suite
passed 61 tests, including 11 Bronze tests. All five scenario delivery files
matched across fresh processes and matched the retained hashes. The focused suite
and child processes made zero network syscalls in the strace observation. No
Docker service or guest ran.

| Legacy delivery boundary | Physical | Unique | Certified sequence | Customer 1 orders / cents | Customer 2 orders / cents |
| --- | ---: | ---: | ---: | --- | --- |
| S00 | 8 | 8 | 0 | 1 / 600 | 1 / 500 |
| S01 | 10 | 10 | 1 | 1 / 1,100 | 1 / 500 |
| S02 | 12 | 12 | 2 | 1 / 1,400 | 1 / 500 |
| S03 | 14 | 14 | 3 | 1 / 900 | 1 / 500 |
| S04 marker and order only | 16 | 16 | 3 | 1 / 900 | 1 / 500 |
| Later S05-A already complete (view 6) | 18 | 18 | 3 | 1 / 900 | 1 / 500 |
| S04 payment (ordinal 3) delivered before item (ordinal 2) | 19 | 19 | 3 | 1 / 900 | 1 / 500 |
| S04 item completes the gap | 20 | 20 | 5 | 2 / 1,600 | 1 / 500 |
| S05-B committed | 22 | 22 | 6 | 2 / 1,600 | 1 / 500 |
| S06 exact S04 replay (view 10) | 26 | 22 | 6 | 2 / 1,600 | 1 / 500 |

A view containing S04 and no later transaction verified sequence 4 and the exact
independent S04 rows. The rollback case moved from S03 to A at sequence 4 and B
at sequence 5 without order 30, item 301 or payment 302. In the B-abort case,
sequence 5 included A's item quantity of 4 and excluded payment 303. The repeated-key
case preserved both updates to item 101 in transaction 7, from 4 to 6 to 5, with
ordinals 1 and 2. Customer 1's final amount was 1,900 cents and customer 2's was
500 cents. The baseline-only case recorded zero payments explicitly and verified
the expected empty relation.

Missing baseline rows and a missing baseline marker each yielded no cut. A
missing S04 marker, a missing ordinal, and a wholly missing transaction held
sequence 3 even with later complete commits present. Conflicting copies of a row
and a marker were rejected with `conflicting delivery`. A marker count below a
present ordinal was rejected. A larger in-bounds count held sequence 3 while the
additional ordinal was absent. A syntactically invalid digest or a digest mismatch
on a complete group was rejected, including a corrupt S05-A digest above the S04
gap. Unknown versions, aliased event/transaction identities and duplicate JSON
fields were rejected. Swapped repeated-key events failed the digest check. Even
after recomputing the digest, swapped events failed the predecessor image check.

Independent processes reproduced the six fields of both cut tuples and matched
literal expected events and checkpoints. The cuts shared catalog identity
`offline-fixture`, stream `synthetic-relational-v1` and generation `v1-seed42-legacy`.

| Local view | Snapshot label | Sequence | Prefix SHA-256 |
| --- | ---: | ---: | --- |
| Old | 6 | 3 | `f22e8c035a2b27134ed88f53221597903ce8f4f66efa3ff48e1cdf7a94a9eea0` |
| New | 10 | 6 | `d36f5edf12c93be6c9f70ddd30f6cb2e8d8db06ed7e750acf7030b906bdc6a1a` |

Presenting new data with the old label yielded a different cut. Changing the
catalog identity also changed the tuple even with the same snapshot number and
same payload. The legacy JSONL measured 14,400 bytes and SHA-256
`61beb3b9f772b7d42087408f272b451cf9b44c1b906ece30aa876df6a2257742`.

## PR review follow-up — schema constraints

The review of `f935f41` identified missing business constraints in the verifier.
Reproducing the review case against that revision, a rehashed S01 group inserted
item 102 with quantity 0. The verifier returned sequence 1 and 600 cents for
customer 1, compared with the expected 1,100. A rehashed S01 group that referenced
order 999 also passed at sequence 6 when S03 subsequently deleted that same item.

The manifest now captures the [fixture rules](../synthetic-workload.md#fixed-requirements)
and [source SQL constraints](../../sql/source/001_fixture_v1.sql). The verifier checks
bounds and enumerated values in each image, preserves immutable columns and checks
unique and foreign keys at every complete boundary in the prefix. The review
regressions recompute marker digests independently after changing rows. The
quantity-zero case fails with `order_items.quantity: expected at least 1`. The
orphan case fails at transaction 1 even when the full view includes the S03 delete.
The same control rejects a duplicate `(order_id, line_no)` that the delete would
otherwise conceal. A baseline with matching manifest and marker digests also
rejects duplicate customer codes.

The procedure above was rerun against the revised verifier. Repository checks and
all 65 unit tests passed, including 15 Bronze tests. All five canonical scenario
hashes matched the original register. The focused suite and child processes again
made zero network syscalls.

## Evidence artifacts

The [scenario digest register](../../tests/fixtures/bronze_v1/sha256.json) retains
the physical and final logical checksums for each case. The
[verification suite](../../tests/unit/test_bronze_fixture.py) independently
compares complete record and checkpoint values and preserves the negative
assertions. The [manifest](../../scripts/bronze/manifest.json) retains the exact
baseline row digests for each generation.

## Interpretation

The fixture markers and independent verifier establish a deterministic synthetic
prefix while individual multi-table changes remain visible as physical deliveries.
The same logical prefix and exact checkpoint persisted across replay despite the
increase in deliveries. R13 and R32 gain offline evidence.

## Limitations and follow-up

The old and new labels identify exported local files. Real catalog identity,
retention and reading exact DuckLake snapshots through the catalog and S3 still
require 3.5 and the Phase 3 gate. Digests detect disagreement with the trusted
fixture manifest and markers. Authenticity and continuous-source coverage remain
open research questions. The verification applies to the fixed four-relation
schema and bounded synthetic streams. Phase 4 owns durable reconstruction and
checkpoint publication.
