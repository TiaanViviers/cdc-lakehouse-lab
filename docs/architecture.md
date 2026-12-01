# Reference architecture for the revised research PoC

The [accepted research direction](decisions/ADR-004-standalone-lakehouse-after-negative-cdc.md) establishes standalone DuckLake and Windmill as the next investigations. The [editable architecture drawing](Data_System.drawio) shows proposed relationships. The lab validates each interface in isolated, incremental Docker groups.

```mermaid
flowchart LR
  F["Phase 1 source fixture runner"] --> O
  G["Offline Bronze event generator · P3"] --> W["Embedded DuckDB loader · P3"]
  O[(Operational PostgreSQL)] -.-> D["Debezium Server · future"]
  D -.-> N["NATS JetStream · future"]
  N -.-> A["Python / DuckDB adapter · future"]
  A -.-> B
  W --> B
  W <--> C[(Standalone PostgreSQL DuckLake catalog)]
  subgraph S3 ["S3-compatible DuckLake-managed Parquet"]
    B[Append-only Bronze]
    S[Silver replicas and cleaned data]
    P[Gold reporting and analytics]
  end
  R["Independent DuckDB reader · P3"] --> C
  R --> B
  B --> X["Windmill DuckDB workers · P4"]
  X <--> C
  X --> S
  X --> P
  M["Windmill server / scheduler"] --> X
  M <--> MS[(Windmill state PostgreSQL)]
  Q["Independent SQL service · P5"] --> C
  Q --> P
  BI[Reporting clients] --> Q
  RE[Request API · P6] --> DB[(Operational request PostgreSQL)]
  M --> J[Windmill operational worker]
  J <--> DB
  P -.-> J
  J --> S3B[Separate S3 batch bucket]
  WB[Controlled write-back · P6] --> DB
  S3B --> WB
  WB --> O
```

## Responsibilities and interfaces

| Role | Responsibility |
| --- | --- |
| Offline Bronze event generator and Python/DuckDB loader | The generator produces baseline, ordered changes and completion markers without a source connection. The loader connects to the catalog and object store to append normalized events and identify retained fixture cuts. [Bronze contract](bronze-ingestion-contract.md) |
| Standalone stock PostgreSQL metadata catalog | Stores table metadata, snapshots and file references. DuckLake clients connect here for metadata. |
| S3-compatible lake storage | Stores DuckLake-managed Parquet objects. DuckDB clients and worker processes perform computation and access both catalog and objects. |
| Independent DuckDB processes | Verify exact current and historical object-backed reads and shared-lake behavior with scoped roles. [Storage strategy](phase-3-storage-strategy.md) |
| Windmill and dedicated state PostgreSQL | Server and scheduler use a separate job-state store. Analytical workers execute DuckDB transforms. Operational workers later prepare synthetic batches. |
| Independent SQL service | Serves reporting clients by reading catalog metadata and actual Gold files. Its own service settings or database are separate from the catalog. [Serving contract](query-serving.md) |
| Operational request PostgreSQL and batch S3 | Request state/progress and immutable object references live in the request DB. Prepared batches live under a separate S3 authorization boundary. [Async contract](async-processing.md) |
| Operational PostgreSQL | Owns committed business rows and transactional write-back receipts. The existing Phase 1 fixture runner executes transactions against this isolated database and provides a reusable source for later operational and CDC research. |

Logical roles can share one physical host with explicit trust and failure boundaries. Phase 3 needs only standalone lake services and clients. Separate health, identity, authorization, data correctness and failure evidence remain required. [Runtime design](local-runtime-design.md)

## Deferred materialization and future integration

Phase 4 uses explicit Windmill Flows and scheduled jobs as the baseline. Validate the self-hosted server, worker groups, secrets, limits and supported DuckDB build. Read a retained Bronze snapshot and apply only a certified contiguous fixture prefix. Investigate atomic publication of related Silver replicas, cleaned datasets and their processing checkpoint. Gate each incremental write on the previous checkpoint so retries and overlapping jobs cannot move it backward or skip a prefix. Verify deterministic retries, full refresh and historical reconstruction, then derive Gold reporting and analytical datasets via SQL with independent data quality and publication checks. Research native Pipelines separately for version/edition support, shared-lake compatibility, external-write triggers, test failures and publication guarantees.

The WHOOP-inspired hypothesis is that append-first ingestion can reduce continuous replica maintenance. Compare immediate materialization per eligible ingest batch against scheduled consolidation of the same append-only events. Use the same inputs and correctness oracle. Measure compute, peak memory, file counts, catalog operations, storage and freshness from ingestion to published output. The potential efficiency gain is a hypothesis. Later operational write-back uses source-side idempotency receipts and explicit commit reconciliation. Real analytical reflection from source commits remains a separate CDC gate.

Phase 2's remote DuckPipe stack, local DuckLake 0.4 and read/run harnesses remain available for historical reproduction. The investigation concluded with M2 unmet. [Closeout](phase-2-closeout.md) · [Cutoff findings](bronze-snapshot-cutoffs.md)

The proposed worker transaction and publication boundaries are under review in [ADR-005](decisions/ADR-005-deferred-materialization.md). The independent reader and shared catalog/object interfaces have [bounded Phase 3 evidence](phase-3-closeout.md). Worker attachment, resources and publication require the [Phase 4 experiments](../backlog/phase-4.md).
