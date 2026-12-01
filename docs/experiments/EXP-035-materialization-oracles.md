# EXP-035 — Offline materialization input and output oracles

- **Date** 2026-12-01
- **Research questions** R13, R32, R33
- **Status** Passed for the bounded offline fixture
- **Operator** Codex
- **Base** `97d64e7320ff56fb6d683687e5e73438f7d7394c` on main
- **Software** CPython 3.12.3 (existing CI pin), GNU Make 4.3, Git 2.43.0, strace 6.8

## Hypothesis

An independent, bounded oracle can reproduce exact Silver and Gold rows at each
certified Bronze fixture cut and expose a plausible aggregate error even when
the candidate preserves the expected keys and row count.

## Preconditions

Use the checked-in seed-42 Bronze v1 input and the five approved generations.
The reference rows draw from literal Phase 1 checkpoints, Phase 3 extensions
and the Phase 4 derived values. The Bronze prefix reference is independently
assembled from expected event membership and row images. The offline positive
control computes observed lines and aggregates from Bronze-certified rows and
compares each keyed value against those references.

**Verified documentation.** On 2026-12-01 the installed CPython 3.12.3 JSON
and hashlib implementations and the datetime docstring were inspected offline.
The oracle uses sorted compact JSON, UTF-8, SHA-256 and UTC timestamp strings
with six fractional digits. The existing Python pin suffices without any
additional dependency. [CPython 3.12.3 JSON source](https://github.com/python/cpython/blob/v3.12.3/Lib/json/__init__.py) · [CPython 3.12.3 hashlib source](https://github.com/python/cpython/blob/v3.12.3/Lib/hashlib.py) · [CPython 3.12 datetime documentation](https://docs.python.org/3.12/library/datetime.html#datetime.datetime.isoformat)

**Decision.** Freeze one enriched current-state line per item, order-line
revenue per customer, and payment count and paid cents per customer. Use
source timestamps and carry the full Bronze tuple in publication lineage.
[Materialization contract](../materialization-contract.md)

## Procedure

1. Run the repository checks and full offline unit suite from the worktree.

   ```sh
   python3 --version
   make help check BASE=origin/main
   sh tests/repository-checks.sh
   make test-unit
   ```

2. Regenerate the register and five legacy row exports in fresh processes
   under two hash seeds. Compare the bytes and trace the focused tests and
   child processes for network syscalls.

   ```sh
   set -e
   oracle_scratch=$(mktemp -d)
   trap 'for oracle_file in "$oracle_scratch"/*; do [ ! -f "$oracle_file" ] || unlink "$oracle_file"; done; rmdir "$oracle_scratch"' EXIT
   for oracle_seed in 0 919; do
     PYTHONHASHSEED="$oracle_seed" python3 -m tests.materialization_oracle digests > "$oracle_scratch/digests-$oracle_seed.jsonl"
     for oracle_cut in 0 3 4 5 6; do
       PYTHONHASHSEED="$oracle_seed" python3 -m tests.materialization_oracle expected legacy "$oracle_cut" > "$oracle_scratch/legacy-$oracle_cut-$oracle_seed.jsonl"
     done
   done
   cmp "$oracle_scratch/digests-0.jsonl" "$oracle_scratch/digests-919.jsonl"
   cmp "$oracle_scratch/digests-0.jsonl" tests/fixtures/materialization_v1/digests.jsonl
   for oracle_cut in 0 3 4 5 6; do
     cmp "$oracle_scratch/legacy-$oracle_cut-0.jsonl" "$oracle_scratch/legacy-$oracle_cut-919.jsonl"
   done
   sha256sum "$oracle_scratch/digests-0.jsonl"
   wc -lc "$oracle_scratch/digests-0.jsonl"
   strace -f -qq -e trace=network -e signal=none -o "$oracle_scratch/network.trace" \
     python3 -m unittest tests.unit.test_materialization_oracle -q
   wc -l "$oracle_scratch/network.trace"
   ```

3. Inspect exact rows for the retained logical cuts. To reproduce the CLI
   smoke test, export both S04 report rows in reverse order, then remove
   customer 1 from a second copy. With the scratch exports from step 2
   available, run:

   ```sh
   python3 - "$oracle_scratch/legacy-4-0.jsonl" "$oracle_scratch" <<'PY'
   import json
   import sys
   from pathlib import Path
   from tests.bronze_fixture_oracle import jsonl

   result, scratch = map(Path, sys.argv[1:])
   report = json.loads(result.read_bytes())["rows"]["gold_reporting.customer_revenue"]
   (scratch / "report.jsonl").write_bytes(jsonl(reversed(report)))
   (scratch / "missing.jsonl").write_bytes(jsonl(report[1:]))
   PY
   python3 -m tests.materialization_oracle compare legacy 4 gold_reporting.customer_revenue "$oracle_scratch/report.jsonl"
   oracle_status=0
   python3 -m tests.materialization_oracle compare legacy 4 gold_reporting.customer_revenue "$oracle_scratch/missing.jsonl" || oracle_status=$?
   test "$oracle_status" -eq 1
   ```

## Expected results

All seven relations match in both directions at each view. Incomplete delivery
holds S03 and replay preserves the final result. Aborted writes remain absent,
deletes remove current-state rows, repeated-key updates retain their last
committed image, and zero-payment customers remain visible. The register and
row exports repeat byte-for-byte. Invalid inputs and incorrect output rows
fail with explicit diagnostics.

## Actual observations

The repository checks and their regression script passed. All 76 unit tests
passed, including eight focused oracle tests. The strace log contained zero
network syscalls across the focused suite and child processes. The register
matched both fresh processes and the checked-in bytes. It contains 28 entries,
26,469 bytes, SHA-256 `39f277ac6d4d17fc3cc7123ce4ecd4873f11fcd60862305b58a22dbf1d75d50d`.
All five legacy row exports also matched byte-for-byte. The CLI reported
`exact match` for the reversed report and exited 1 with
`missing key customer_id=1` for the second file.

There were zero keyed differences in 224 relation comparisons across the
31 physical batch boundaries and the isolated legacy S04 view. Each comparison
included all observed columns and exact values. The register includes per-table
digests and complete rows can be regenerated for any listed prefix.

| View | Sequence | Reporting customer 1 / 2 (orders, cents) | Analytics customer 1 / 2 (payments, cents) |
| --- | ---: | --- | --- |
| Legacy baseline | 0 | (1, 600) / (1, 500) | (0, 0) / (1, 500) |
| Legacy held S03 | 3 | (1, 900) / (1, 500) | (0, 0) / (1, 500) |
| Isolated S04 | 4 | (2, 1,300) / (1, 500) | (1, 400) / (1, 500) |
| Legacy post-gap including A | 5 | (2, 1,600) / (1, 500) | (1, 400) / (1, 500) |
| Legacy final and replay | 6 | (2, 1,600) / (1, 500) | (2, 600) / (1, 500) |
| S04 rollback final | 5 | (1, 1,200) / (1, 500) | (1, 200) / (1, 500) |
| S05-B abort final | 5 | (2, 1,600) / (1, 500) | (1, 400) / (1, 500) |
| Repeated key final | 7 | (2, 1,900) / (1, 500) | (2, 600) / (1, 500) |
| Zero payments | 0 | (1, 600) / (1, 500) | (0, 0) / (0, 0) |

At the held view, item 102 was absent from the replica and cleaned lines.
Order 30, item 301 and payment 302 appeared together at isolated S04. All three
were absent in the rollback generation. The B-abort generation held A's
item quantity of 4 and excluded payment 303. The repeated-key case finished
with item 101 at quantity 5 and `updated_at` at 00:07 UTC. In the zero-payment
case the payment replica contained no rows.

| Negative control | Observed rejection |
| --- | --- |
| Missing or duplicate report key | `missing key customer_id=1` or `duplicate actual key customer_id=1` |
| Wrong cents, floating-point cents, null timestamp, extra field | Exact field and type difference |
| Payment join at customer grain | Customer 1 measured 3,200 cents with both customer keys and order counts intact. Expected 1,600. |
| Invalid frozen tuple, missing baseline or later contents at held label | Identity, independent fixture prefix, or view-certification error |
| Rehashed internally consistent alternative payment history | Independent prefix digest disagreed; supplying the original frozen digest also rejected the altered view. |
| Contradictory row or marker, unknown schema or contract version above gap | `conflicting delivery`, `unknown row schema version` or `unknown contract version` |

## Evidence and interpretation

The [focused verification suite](../../tests/unit/test_materialization_oracle.py)
preserves the controls and the [digest register](../../tests/fixtures/materialization_v1/digests.jsonl)
preserves the expected bytes. R13 and R32 gain offline evidence for exact
current-state rows and both Gold domains across incomplete delivery, replay
and alternate histories. R33 gains a fixed parity criterion for its future
paired experiment.

## Limitations and follow-up

This experiment uses synthetic file views, with the snapshot identity supplied
by the offline harness. The future guarded lake reader must prove the actual
catalog identity, retained read and referenced file access. SQL schemas,
worker attachment, checkpoint and domain publication, retries, and resource and
freshness measurements remain open for 4.3–4.9. The offline trace records test
processes and children. No guest, service or VM lease was used.
