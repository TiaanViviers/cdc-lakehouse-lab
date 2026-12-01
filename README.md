# CDC Lakehouse Lab

A reproducible data-engineering research environment exploring PostgreSQL change data capture, standalone DuckLake, DuckDB, Windmill, SQL query serving, asynchronous operations and end-to-end observability.

> **Status (2026-12-01).** Phase 1 passed. Phase 2 concluded as a negative DuckPipe investigation, with **M2 unmet** and DuckPipe discontinued as the active CDC candidate. The approved standalone DuckLake backlog is published. The final Phase 2 handover follows review and merge of the publication record. [Closeout](docs/phase-2-closeout.md) · [Accepted ADR](docs/decisions/ADR-004-standalone-lakehouse-after-negative-cdc.md) · [Published Phase 3 backlog](backlog/phase-3.md)

## What we are building

A staged Docker-based data platform laboratory with **two distinct paths**:

1. **Analytical ingestion and serving:** A deterministic generator produces synthetic events. An embedded DuckDB client appends them to DuckLake Bronze using a standalone PostgreSQL metadata catalog and S3-compatible Parquet. Windmill workers will research deferred Silver materialization and domain-specific Gold pipelines. Independent DuckDB clients verify the shared lake. A separate SQL serving candidate reads Gold through both catalog metadata and object data.
2. **Asynchronous operational processing:** A request API and separate durable request PostgreSQL accept synthetic jobs. Windmill operational workers prepare batches in a separate S3 bucket. Controlled write-back validates and commits each batch idempotently to operational PostgreSQL.

Future CDC research may investigate PostgreSQL → Debezium Server → NATS JetStream → Python/embedded DuckDB ingestion. Phases 3–4 use synthetic Bronze. [Editable architecture](docs/Data_System.drawio) · [Architecture spec](docs/architecture.md) · [Bronze contract](docs/bronze-ingestion-contract.md)

## Work in stages

| Phase | Outcome |
| --- | --- |
| 0 | Specifications, compatible-version research, repository foundations |
| 1 | Synthetic source PostgreSQL and deterministic event generator |
| 2 | Concluded historical DuckPipe investigation, M2 unmet |
| 3 | Standalone DuckLake, synthetic Bronze, S3 Parquet and independent reads |
| 4 | Windmill workers, explicit Flows, deferred Silver and Gold publication |
| 5 | Dedicated logical SQL query service for Gold and reporting-client tests |
| 6 | Asynchronous request DB, S3 batch artifacts and idempotent operational write-back |
| 7 | Unified human-facing observability and guided demonstrations |
| 8 | Cross-system fault injection, consistency, scaling and recovery findings |

Every phase has its own exit gate, and **basic inspection is required from phase 1**. See [roadmap](docs/roadmap.md).

## Read before coding

- [Vision and boundaries](docs/vision.md)
- [Architecture and environment placement](docs/architecture.md)
- [Full PoC specification](docs/poc-specification.md)
- [Query-serving research contract](docs/query-serving.md)
- [Asynchronous operational processing contract](docs/async-processing.md)
- [Research questions](docs/research-questions.md)
- [Component compatibility and candidate versions](docs/compatibility-matrix.md)
- [Local runtime design](docs/local-runtime-design.md)
- [Phase 0 closeout and approval gate](docs/phase-0-closeout.md)
- [Phase 1 closeout and Phase 2 handover](docs/phase-1-closeout.md)
- [Phase 2 closeout and proposed Phase 3 backlog](docs/phase-2-closeout.md)
- [Development guide](docs/development-guide.md)
- [Roadmap and dependencies](docs/roadmap.md)
- [Ticket naming / issue numbering](docs/issue-conventions.md)
- [GitHub project workflow](docs/project-management.md)
- [Agent rules](AGENTS.md)

## Developer checks

Run `make help` and `make check` from the repository root with Git and GNU Make. The checks cover changed-line whitespace, ignored and tracked paths, and environment placeholders. Run `make test-unit` with CPython 3.12.3 for the offline fixture oracle checks. See the [development guide](docs/development-guide.md#repository-validation) for the reproducible commands and results.

## Run the source profile

Use the [PostgreSQL source profile runbook](docs/source-profile.md) to stage PostgreSQL 16.16 and start it through the isolation gate in a dedicated VM.

## GitHub issues

Ticket IDs use **`phase.sequence`**, for example **`1.12 Implement Python generator`**. This is a project ticket ID in the *title*, not the GitHub-generated issue number (e.g. `#34`). Allocate per-phase sequence values through the backlog registry; never silently renumber existing tickets. Do not create actual implementation issues until backlog review.

## Research principles

- Source of operational truth stays in PostgreSQL; DuckLake is the canonical **analytical** copy, not a second authoritative voucher ledger.
- **Write-back is a controlled business operation** using source-side transactional receipts.
- Metadata PostgreSQL, query-serving PostgreSQL, Windmill state PostgreSQL, and operational request PostgreSQL are **distinct roles**. Their physical placement can be consolidated during the lab.
- S3-compatible storage is not a compute engine; the DuckLake data bucket and the operational batch bucket have separate data contracts.
- Managerial approval authorises investigating the design, **not** a claim that integration, RDS support, reliability or performance is verified.
- Use synthetic, generic data and no corporate/client identifiers, credentials or production access. This repository is public; check applicable IP/employment rules before distributing further work.

## References

[PostgreSQL logical replication](https://www.postgresql.org/docs/16/logical-replication.html) · [pg_duckpipe](https://github.com/relytcloud/pg_duckpipe) · [pg_ducklake](https://github.com/relytcloud/pg_ducklake) · [DuckLake](https://ducklake.select/docs/stable/) · [Windmill Pipelines](https://www.windmill.dev/docs/core_concepts/pipelines)
