# EXP-033 — Review standalone evidence for Windmill handover

- **Date and operator** 2026-12-01, Codex
- **Baseline** main at `7161678`, planning branch `docs/3.9-phase-4-plan`, CPython 3.12.3
- **Status** Passed offline evidence review. Formal M3 decision requested.
- **Research questions** R06, R07, R09–R16, R29–R33

## Hypothesis and preconditions

The committed observations should identify two independent catalogs with equivalent logical receipts and cuts, and the checked-in fixture should reproduce the recorded final delivery digest. This review uses the merged Phase 3 files and public project state. EXP-032 records the exact software builds and supervised guest procedure.

## Procedure and observed results

From the repository root under Bash:

```bash
set -eo pipefail
for record in docs/experiments/evidence/EXP-0{26,28,29,31,32}.sha256; do
    sha256sum -c "$record"
done
for run in A B; do
    awk '/^Bronze fixture equality/ {exit} /^(Batch|Cut) /' \
        "docs/experiments/evidence/EXP-032-run-$run.txt"
done | python3 tests/integration/bronze-loader/compare-runs.py /dev/stdin
python3 -m scripts.bronze.generate legacy | sha256sum
make check BASE=origin/main
sh tests/repository-checks.sh
make test-unit
```

All six recorded transcript hashes matched. The comparator returned distinct catalog UUIDs, versions 2–11 in both, and a match across ten receipts and eleven initial cuts, including stream/generation identities, digests and exact reports. Regeneration returned `61beb3b9f772b7d42087408f272b451cf9b44c1b906ece30aa876df6a2257742`, matching EXP-032. Repository checks, five check regressions and 68 unit tests passed. [Comparator](../../tests/integration/bronze-loader/compare-runs.py) · [Expected and observed cuts](EXP-032-standalone-phase-3-gate.md#fresh-gate-runs)

Inspect project state with the following read-only commands. At review time 3.1–3.8 were closed, #74 was open, and no 4.x issues or Phase 4 milestone existed. The PR #83 review records an independent transcript comparison and leaves formal M3 acceptance to handover.

```bash
gh issue list --state all --limit 500 --json number,title,state
gh api --paginate 'repos/TiaanViviers/cdc-lakehouse-lab/milestones?state=all'
gh pr view 83 --json mergedAt,reviews
```

## Interpretation, limits and follow-up

The checks corroborate the fixture and the recorded gate runs. Guest isolation, object access, faults and measured resource use rely on the original guest evidence. No new VM or Windmill trial was run. The review recommends M3 acceptance within the [standalone limits](../phase-3-closeout.md). [ADR-005](../decisions/ADR-005-deferred-materialization.md) and the [proposed tickets](../../backlog/phase-4.md) set out the hypotheses requiring new experiments and explicit maintainer approval.
