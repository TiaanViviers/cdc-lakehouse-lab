# EXP-024 — Final Phase 2 evidence and standalone handover review

- **Date:** 2026-12-01
- **Research questions:** R02–R07, R09, R13, R15, R29–R32
- **Status:** Offline review complete. M2 unmet. Standalone M3 runtime untested.
- **Ticket:** [2.10 / #47](https://github.com/TiaanViviers/cdc-lakehouse-lab/issues/47)
- **Base:** `2bfea7acf32c3e31d010f9fba42e97a12e5e7b31` on `origin/main`
- **Tools:** CPython 3.12.3, Git, GNU Make, GitHub CLI 2.45.0. [Historical runtime pins](EXP-020-phase-2-cdc-gate.md#artifact-identities-and-review-inputs) · [Standalone candidate artifacts](../phase-3-storage-strategy.md#candidate-pins-and-documented-support)

## Hypothesis

The recorded evidence supports a concluded negative DuckPipe investigation while a separate synthetic storage gate is feasible to plan. A matching client/extension set is available for a fresh format 1.0 catalog. Runtime storage and transformation outcomes require independent experiments.

## Preconditions

Use the committed v1 oracle, redacted historical evidence, reviewed PR heads, and public release and registry metadata. No lab services are required for this review.

## Procedure

1. Fetch main and inspect the repository's all-state issue inventory, issue comments and closure reasons, PR #57/#58/#62–64 records, all milestones and Project 3 items and fields. For closure reasons use `gh api repos/TiaanViviers/cdc-lakehouse-lab/issues/<number>` with `.state_reason`, since CLI 2.45.0 omits that field from `gh issue view --json`. Read PR #64's review at the archived head.
2. Run the repository checks from the staging branch with CPython 3.12.3. Verify the checksummed evidence and compare EXP-023 evidence files byte for byte against their copies in the reviewed head.
3. Use `tests.fixture_oracle.load_expectations` and `compare_checkpoint` for each source/target projection. Use `checkpoint` in EXP-020 keyed JSONL, `step` of EXP-022 `parity` records, and `check` of EXP-023 keyed JSONL. For its supplemental update expect S01 with item 102 quantity 4 and `updated_at` at `2026-01-01T00:07:00Z`, and customer 1's aggregate at 2600 cents. The supplemental deletion is exact S00. Compare target differences to the saved list for each negative.
4. Inspect DuckDB 1.5.6 release CLI metadata, CPython 3.12 wheel metadata, and Docker Hub index/platform records at the URLs in the [storage strategy](../phase-3-storage-strategy.md#candidate-pins-and-documented-support). Download the three official extension gzip artifacts. Hash using `sha256sum` and inspect the decompressed footer with `gzip -dc "$artifact" | tail -c 512 | strings`. Verify the DuckLake initializer at the footer's source revision. Review Debezium 3.4 envelope concepts and Windmill worker and Pipeline documentation, without selecting CDC or Phase 4 implementation pins.
5. Resolve internal inline Markdown links and anchors throughout tracked documents, parse the drawing's XML and check node/edge references and required flows. Parse the YAML registry, compare Phase 3 IDs and headings with the draft and GitHub inventory, and review the changed scope against main and the original M2 requirements.

```bash
make help check BASE=origin/main
make test-unit
sh tests/repository-checks.sh
for n in 011 015 017 018 019 020 022 023; do
    sha256sum -c "docs/experiments/evidence/EXP-$n.sha256" || exit 1
done
```

## Expected results

Exact previously successful held reads and the two known EXP-023 target differences are reproducible offline. Historical M2 requirements and runtime remain intact. All draft Phase 3 IDs are unused remotely, and the proposed artifact set resolves.

## Actual observations

- Fetched main at the stated base. All 28 issues and 28 Project 3 items were visible. Milestones 1 and 2 were closed and milestone 3 was open. #47 was open in Backlog. #59 closed completed, #60 and #61 closed not planned, all three Done on the board. PR #63 was merged and PR #64 was closed unmerged at the reviewed head. No Phase 3 issue or milestone existed. [Disposition and evidence links](../phase-2-closeout.md#final-disposition)
- Repository checks passed, all 50 offline tests passed, and all five repository regression controls passed. All 12 checksum entries matched. The EXP-023 evidence and checksum list match the reviewed head byte for byte. EXP-020 matched 24 side-specific checkpoint exports, EXP-022 matched 72, and EXP-023 matched 30 source and 28 target exports. Guests 42 and 49 differed exactly as recorded: missing item 102 and a lower customer 1 total. The retained telemetry assigns them to different initial COPY failure boundaries. No historical evidence, executable test or runtime files were removed or altered.
- Extension downloads matched the recorded SHA-256 hashes, and all three footers identified engine 1.5.6 and Linux amd64. Catalog format 1.0 is supported by the pinned initializer. Stock PostgreSQL and SeaweedFS registry index and platform records matched the candidate pins.
- Internal Markdown targets and heading fragments resolved. The editable drawing parsed with 25 valid edges and required architecture paths. The nine Phase 3 draft IDs, headings and dependency references matched the YAML registry with zero remote collisions. The standalone gate invokes synthetic contract and lake acceptance; historical CDC remains a separate investigation.

## Evidence artifacts

[EXP-019](EXP-019-cdc-visibility.md) · [EXP-020](EXP-020-phase-2-cdc-gate.md) · [EXP-021](EXP-021-phase-2-closeout-review.md) · [EXP-022](EXP-022-sparse-feedback.md) · [EXP-023](EXP-023-copy-boundary.md) · [Live administrative baseline](../project-management.md#configured-github-resources)

## Interpretation

EXP-022 reproduced the sparse defect. The experimental COPY patch repairs one witnessed equality case, with a separate incomplete convergence case still reproduced. Neither establishes a complete correction. A fresh standalone DuckLake experiment is independent of both failures. The candidate artifacts support planning, and operational compatibility still needs observation in the lab.

## Limitations and follow-up

This review did not start a guest, load extensions, run PostgreSQL/DuckLake/S3, or rerun DuckPipe or candidate runtime trials. Draw.io inspection was structural. Full historical serial archives remain outside Git. Review the detailed Phase 3 plan, approve publication explicitly, then follow the [handover workflow](../project-management.md#approved-phase-3-publication-and-phase-2-transition).
