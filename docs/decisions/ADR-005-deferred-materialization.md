# ADR-005 — Consume retained synthetic Bronze cuts in explicit Windmill Flows

- **Status** Proposed for explicit maintainer approval, 2026-12-01
- **Scope** Phase 4 only, R10–R16, R30–R33
- **Context** The standalone gate establishes independent reads and bounded multi-table transactions. A single durable lake commit can still contain an incomplete fixture transaction. [Phase 3 review](../phase-3-closeout.md) · [ADR-004](ADR-004-standalone-lakehouse-after-negative-cdc.md)

## Proposed decision

Keep the Phase 3 catalog, object root, designated append-only loader and [v1 contract](../bronze-ingestion-contract.md). A scheduled explicit Flow selects a retained Bronze version, verifies it and freezes (catalog UUID, snapshot ID, stream, generation, highest contiguous sequence, prefix digest) for all attempts. Pass identifiers between jobs. Each worker opens its own guarded connection to the catalog and managed objects. Persist job IDs, attempts and schedule state in Windmill's state PostgreSQL. The lake owns publication lineage and checkpoints.

Use a bounded Python job with the staged Phase 3 wheel and signed extensions to investigate ordinary DuckDB SQL inside the worker. Check the exact engine from the executing process. Trial one writer at a time initially. Candidate Silver transaction reads and checks the previous checkpoint, applies the complete interval in logical order to related replicas and cleaned outputs, verifies invariants, and writes the new checkpoint and input lineage in the same lake commit. Make overlapping writers contend on the same checkpoint row, including initialization under one designated bootstrapper. A stale attempt must re-read the committed state and reconcile its original cut. Equal sequence/digest can give a no-op even at a later physical delivery cut. Reject divergent digests, generation changes and regressions. Exercise full refresh at the same cut and historical reconstruction in isolated targets.

Each Gold domain consumes an explicit published Silver snapshot, computes and validates its candidate rows before publication and commits output and lineage together. A cold reader must be able to trace each Gold version back to the exact Silver and Bronze inputs. Domains may complete at different times. Exposing a cross-domain consistent result would require a verified common release marker. Retain input and output versions and referenced files until retries and verification finish. If an input expires, the run fails closed. A lost acknowledgement requires reconciling the lake receipt and exact state before any replay. A job status alone cannot certify publication.

## Alternatives and consequences

Immediate application after each eligible ingest batch supplies the comparison for scheduled consolidation. Batching can reduce commits and increase freshness lag. Native Pipelines offer asset lineage but Community data tests can report failure after publication. Evaluate them on isolated probe assets. A native SQL worker may ship a different engine. Neither managed Windmill storage nor a catalog migration is authorized as a compatibility fix. The independent SQL service and operational write-back belong to later phases.

## Documentation verified on 2026-12-01

- Windmill Community v1.883.0 tagged Compose uses separate server/worker modes, worker groups and PostgreSQL 18. Its example includes a privileged worker. Verify the selected image's Linux amd64 digest, wheel ABI, permissions, sandbox, effective limits and offline dependencies before admitting a job. The initial state DB candidate is PostgreSQL 18.7. [Tagged Compose](https://github.com/windmill-labs/windmill/blob/v1.883.0/docker-compose.yml) · [Candidate image pins and licence](../compatibility-matrix.md)
- The tagged native runner specifies Rust duckdb crate 1.20000.1. That dependency does not establish ABI compatibility with the signed 1.5.6 artifacts. Windmill documents managed lake attachment and separate semantics for ordinary external attachment. [Runner source](https://github.com/windmill-labs/windmill/blob/v1.883.0/backend/windmill-duckdb-ffi-internal/Cargo.toml) · [DuckLake integration](https://www.windmill.dev/docs/core_concepts/persistent_storage/ducklake)
- Schedules accept a Flow and arguments. Current docs describe six-field cron for new schedules. Pipelines are alpha and Community commits before data tests, while Enterprise documents in-transaction auditing. Test both trigger origin and visibility on the candidate release. [Schedules](https://www.windmill.dev/docs/core_concepts/scheduling) · [Pipeline editions](https://www.windmill.dev/docs/core_concepts/pipelines#community-vs-enterprise)

## Re-evaluation triggers

Stop on an unsupported runner, offline dependency, resource or privilege requirement, expired cut, visible failed candidate or non-atomic checkpoint. Record the exact failed interface and request a scoped decision before changing the budget, edition, lake or execution path. M4 acceptance requires an explicit Flow and independent correctness evidence. The Pipeline result and any efficiency advantage receive separate verdicts. [Draft experiments and gate](../../backlog/phase-4.md)
