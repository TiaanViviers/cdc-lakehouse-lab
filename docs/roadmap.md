# Phased implementation roadmap — full PoC

This is a **dependency order**, not evidence that any component works. The full logical topology is approved for research. Initial development is local, synthetic and incremental.

| Phase | Title | Implementation slice | Exit proof |
| --- | --- | --- | --- |
| **0** | Research / repository foundation | Docs, ADRs, compatibility matrix, local runtime conventions | Architecture and version assumptions reviewed |
| **1** | Operational source simulator | Isolated PG16, bounded WAL settings, deterministic Python generator and SQL inspection | Exact S00–S06 rows and aggregates, transaction and retry evidence, source inspection |
| **2** | DuckPipe CDC | Remote logical source, CDC worker, local DuckLake, publication and slots | Exact snapshot and ongoing rows, bounded restart and WAL recovery, measured visibility limits |
| **3** | DuckLake catalog / object storage | Standalone PG metadata, managed S3 Parquet, synthetic Bronze and embedded DuckDB clients | Independently verified M3 across fresh environments |
| **4** | Windmill transformation engine | Self-hosted server, state PG and DuckDB workers, explicit Flows and separate Pipelines research | Atomic Silver/checkpoints, retries, verified Gold and measured materialization trade-offs |
| **5** | Reporting SQL serving | Independent PG-compatible SQL endpoint using pg_ducklake candidate; catalog + S3 Gold access | SQL clients query correct Gold, with measured concurrency/failures |
| **6** | Asynchronous operational processing | Request API/PG, Windmill ops worker, separate S3 batch bucket, controlled write-back | Request persists through source outage; exactly-once effects on retry |
| **7** | Unified observability / operator UX | Live status views, pgAdmin, S3 console, Windmill UI and optional Streamlit lab dashboard | Guided trace for fixture-to-Gold and async requests with logs and evidence |
| **8** | Integrated resilience and evaluation | Cross-component interruption/replay, consistency, resource measurements, ADRs | Reproducible findings / limitations / feasibility conclusions |

**Cross-cutting rule:** Basic observability and correctness checks must ship with **each** phase. Phase 7 only integrates and polishes what was already inspectable.

The [Phase 3 technical review](phase-3-closeout.md) records M3 acceptance in the synthetic scope. The [Phase 4 ticket set](../backlog/phase-4.md) is approved and published.

## Dependency sketch

```text
0 → 1 → 2 (historical investigation concluded; M2 unmet)
0 → 3 → 4 → 5
    1 + 4 → 6
        4 + 5 + 6 → 7 → 8
```

Operational Phase 6 requires the source (phase 1), durable worker orchestration (phase 4), and optionally a Gold snapshot (phase 4); it does **not** require a reporting SQL endpoint, despite following Phase 5 in the preferred learning order. Phase 5 requires the lake and Gold tables. Observability incrementally covers both branches.

## Phase records and later research areas

- **Phase 0:** see the [closeout and approval gate](phase-0-closeout.md).
- **Phase 1:** technical source gate met and the Phase 2 backlog published. See the [closeout](phase-1-closeout.md) and [source simulator backlog](../backlog/phase-1.md).
- **Phase 2:** Investigation concluded, M2 unmet. DuckPipe discontinued as the active candidate and integrated corrective revalidation cancelled. [Closeout](phase-2-closeout.md)
- **Phase 3:** Approved backlog published. Verify standalone catalog and managed S3 files with a deterministic append-only input and independent readers/writers. [Backlog](../backlog/phase-3.md) · [Storage strategy](phase-3-storage-strategy.md)
- **Phase 4:** Investigate self-hosted Windmill server, separate state database, worker groups, scheduling, limits and secrets. Use embedded DuckDB and explicit Flows to process a certified fixture prefix and atomically publish related Silver tables and checkpoints. Verify retries, full refresh, historical replay, SQL Gold, and publication with independent data quality checks. Evaluate native Pipelines separately for maturity, edition, shared catalog, triggers and publication. Compare immediate materialization with scheduled consolidation using compute, memory, file counts, catalog operations, storage and freshness.
- **Phase 5:** separate SQL-serving container/PG extension, remote catalog access, S3 Gold read, read-only roles, concurrent query benchmark, restart.
- **Phase 6:** request-store schema/state transitions, client intake, Windmill job claim, artifact write/read, commit receipts, retry/outage experiments.
- **Phase 7:** fixture/source/lake/worker/reporting/request inspection pages and trace IDs, optional consolidated dashboard.
- **Phase 8:** controlled fault matrix, storage pressures, cross-table consistency, reconciliation, reproducibility report and architecture recommendation.

Real CDC with Debezium Server, NATS JetStream and a lightweight DuckDB adapter is deferred pending independent approval and evidence.

## GitHub ticket scheme

Every actual ticket title begins with a stable **`<phase>.<number>`** identifier, e.g. **`1.12 Implement Python generator`**. The sequence is per phase; numbers are never recycled or renumbered after publication. GitHub `#123` is a separate global issue number. See [ticket conventions](issue-conventions.md) and [backlog index](../backlog/README.md). Do not publish issues automatically from this roadmap.

## Phase transition is part of every milestone

Each milestone ends with a **mandatory, last-to-complete transition ticket**: reconcile research findings and ADRs, review/update scope, create the **next milestone only**, draft/approve and publish its tickets, reserve IDs and add them to the shared board. Later phases are not pre-ticketed. The transition issue is last in *completion order* even if new phase-specific issues receive higher ticket IDs during research. Phase 8 ends with a final closeout ticket instead of automatically creating Phase 9. See [GitHub project workflow](project-management.md).

## Phase completion discipline

No milestone is complete merely because Docker containers are healthy or an agent reports success. Require reproducible commands, data correctness checks, evidence from UIs/logs, version pins and relevant research-question updates.

## Research gates

A blocker in a proposed integration is a **research finding**, not permission to hide an alternate topology. Capture negative evidence, raise an ADR and update the relevant dependency plan before changing the implementation.
