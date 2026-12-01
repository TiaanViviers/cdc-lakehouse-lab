# ADR-004 — Continue with a standalone lakehouse after the negative CDC investigation

- **Status:** Accepted direction for the research lab, 2026-12-01. Phase 3 backlog approved and published. [Publication record](../../backlog/phase-3.md#verified-publication)
- **Scope:** Phase 2 disposition, Phase 3 input and storage boundary, Phase 4 transformation direction
- **Related research IDs:** R01–R16, R28–R33
- **Supersedes:** [ADR-003](ADR-003-phase-2-gate-and-phase-3-boundary.md) transition prerequisites, proposed corrective revalidation, colocated writer/catalog, and held DuckPipe input for Phases 3 and 4.

## Context

Phase 2 demonstrated exact held current-state reads and scoped same-slot recovery. It failed the unchanged M2 criteria on sustained sparse WAL retention and initial COPY convergence. EXP-022 reproduced the feedback stall with exact data. The committed-prefix checkpoint invariant was proposed and remains unverified as a correction. EXP-023 repaired one witnessed CATCHUP equality failure in a candidate build, then demonstrated a second committed-row miss during slot initialization. EXP-019 showed partial source effects in stable lake snapshots. No verified continuous-source completion boundary exists on the tested pin. [Phase 2 closeout and reviewed evidence](../phase-2-closeout.md)

Upstream maturity and independently demonstrated production adoption were insufficient for the intended use case in the maintainer’s assessment. Continuously maintaining source-shaped replicas could also incur avoidable compute, catalog and storage costs. The lab has no measured cost comparison yet.

## Decision

Conclude Phase 2 with **M2 unmet**, discontinue DuckPipe development as the active CDC path, and cancel the integrated corrective revalidation. Preserve historical pins, code, tests and evidence. The maintainer authorizes standalone lakehouse research independently of M2.

Phase 3 uses a deterministic synthetic generator and a standalone embedded DuckDB writer with the DuckLake extension. The writer appends versioned fixture events to a fresh lake with a stock PostgreSQL metadata catalog and S3-compatible DuckLake-managed Parquet. Independent clients use both endpoints. The synthetic input contract replaces the DuckPipe-generated Bronze dependency. Phase 4 investigates scheduled, transaction-aware Silver materialization and Gold publication from retained Bronze cuts, using explicit Windmill Flows first and native Pipelines as a separate research candidate. [Bronze contract](../bronze-ingestion-contract.md) · [Phase 3 strategy](../phase-3-storage-strategy.md)

Defer real CDC. The preferred future research candidate is PostgreSQL → Debezium Server → NATS JetStream → lightweight Python adapter using embedded DuckDB → DuckLake Bronze. This choice sets a direction for investigation. The maintainer’s authorization applies to the research lab.

## Alternatives considered

- Complete the sparse and COPY corrections on a common build before proceeding. This would address the historical gate directly and requires additional connector work and a proof of continuous-source transaction coverage.
- Immediately replace DuckPipe with Debezium and JetStream. This would bring source snapshot, transport, acknowledgement and adapter failure modes into the storage and worker experiments before their boundaries are established.
- Keep the 0.4 catalog or migrate it. This could reuse historical lake data and would carry forward the consumer’s format and compatibility constraints. A clean disposable catalog isolates the new research from migration.
- Materialize replicas on each ingestion cycle. This provides a freshness baseline for the later comparison. Append-first storage preserves events for replay and allows independent scheduling of consolidation.

## Consequences

Storage and worker experiments can proceed on deterministic, inspectable inputs while preserving the real CDC findings. Tests can isolate file access, snapshots, writer conflicts and failure recovery. Synthetic completeness markers make replay tractable, and agreement on synthetic cuts establishes only the contract exercised by the fixture. Deferred consolidation introduces freshness lag, retention requirements, incomplete-prefix handling and checkpoint/replay complexity. Measure compute, memory, file counts, catalog operations, storage and freshness before drawing efficiency conclusions.

The independent M3 gate proves standalone storage and the fixture interface. M4 owns transformation, retry and publication proof. Later serving needs catalog metadata plus Gold Parquet. Later operational write-back needs its own source-side receipts and independent request store. Keep source PostgreSQL, DuckLake metadata, Windmill state and operational request databases conceptually separate.

## Evidence and re-evaluation triggers

After M3/M4 evidence and a separately approved CDC research scope, verify pinned Debezium Server and JetStream artifacts, sink support, source permissions and WAL bounds. Require controlled baseline-to-stream cutover, missing/duplicate/out-of-order delivery, cross-table transaction completion and ordering, broker persistence and retention, retries and restart at each acknowledgement boundary, schema evolution, and exact fixture parity under faults. Prove that broker/source progress cannot outrun recoverable DuckLake publication. Compare resource use and latency under a bounded workload. Revisit the synthetic adapter seam if those results expose coverage gaps. Integrated acceptance of any real CDC path requires a new explicit gate and evidence. [Research register](../research-questions.md) · [Debezium PostgreSQL envelope](https://debezium.io/documentation/reference/3.4/connectors/postgresql.html)
