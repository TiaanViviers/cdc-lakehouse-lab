# Full PoC specification — v0.3

**Scope:** The full logical reference architecture is accepted for the research PoC; the component integrations and suitability are **unverified** until demonstrated. Build each dependency milestone independently. No corporate credentials, internal records or actual production access.

## Intended demonstration

Deterministic synthetic events → embedded DuckDB ingestion → append-only DuckLake Bronze using standalone PostgreSQL metadata and S3-compatible Parquet → Windmill worker/DuckDB materialization of Silver replicas, cleaned datasets and Gold → independent SQL serving over the catalog and Gold files.

The separate operational path persists a synthetic request, prepares a batch in a distinct S3 bucket and commits it idempotently to operational PostgreSQL. Future real CDC research would test reflection of those committed effects into Bronze. [ADR-004](decisions/ADR-004-standalone-lakehouse-after-negative-cdc.md)

## Functional requirements

| ID | Required feature / proof |
| --- | --- |
| F01 | Source PG16 with deterministic related synthetic tables and insert/update/delete/multi-table commits |
| F02 | Historical M2 initial DuckPipe snapshot and exact row parity. Held evidence exists; concurrent COPY remains blocked. |
| F03 | Historical M2 ongoing CDC and bounded WAL/recovery. Held data and scoped recovery were verified; sustained sparse retention failed. |
| F04 | DuckLake PostgreSQL metadata catalog + S3-compatible Parquet; independent DuckDB client sees correct rows/snapshots |
| F05 | Bronze/Silver/Gold transformations produce verified reporting and ML-like outputs; SQL compute occurs in worker, not object store |
| F06 | Windmill server, scheduler, own PostgreSQL and workers; compare explicit Flows and asset-based Pipelines |
| F07 | Versioned synthetic baseline, ordered insert/update/delete events, explicit completion and retained reproducible cut; Phase 4 validates transaction-aware Silver publication. |
| F08 | Independent **logical** PostgreSQL-compatible reporting SQL endpoint accesses catalog **and** S3 Gold; external `psql`/driver client reads correct data |
| F09 | Basic concurrent reporting query measurements, read-only controls, restart/error tests (not an enterprise SLA) |
| F10 | Asynchronous API persistently accepts generic requests even when source is unavailable, with request ID/idempotency |
| F11 | Request PostgreSQL tracks job lifecycle, retries, immutable S3 object ref/version/checksum/progress |
| F12 | Windmill operational worker generates synthetic batch into a separate S3 bucket; no need for reverse CDC or direct Bronze mutation |
| F13 | Controlled write-back validates and commits batches into source with source-side transactional receipts; retries produce no duplicate effects |
| F14 | Deferred real CDC research verifies source-to-Bronze reflection without a loop; Phase 6 verifies write-back independently. |
| F15 | Inspect the fixture, catalog, referenced objects, worker, query and request states. Preserve historical CDC inspection. |
| F16 | Controlled fault experiments: broken catalog/S3, loader failure, worker crash, source outage during write-back, duplicate requests |

## Acceptance strategy

Phase 0 requires reviewed documentation, version provenance and repository checks. Each implementation phase requires (1) observable running components, (2) actual row/aggregate correctness checks using deterministic fixtures, (3) exact reproducible commands and version pins, (4) recorded experiment evidence, and (5) explicit limitations. A green Docker status, a WAL LSN, or a successful workflow badge **does not** prove correctness.

### Phase-by-phase exit gates

- **M0:** Documentation reviewed; upstream version/edition matrix, licence constraints and safe Docker baseline agreed.
- **M1:** Deterministic source scenarios reproduce exact intended states; inspect SQL and bounded WAL settings on the isolated source. Phase 2 establishes publications, slots and consumer behavior.
- **M2:** DuckPipe remote initial copy and committed inserts, updates and deletes converge exactly in the simplest supported local DuckLake sink. Verify rollback exclusion and same-slot recovery within declared WAL, disk and time bounds. Record actual catalog format and observed multi-table visibility limits. See the [verification protocol](verification-plan.md#phase-gate-checklist). **Disposition: unmet.**
- **M3:** Verify the [standalone gate](../backlog/phase-3.md#38-verify-the-standalone-phase-3-gate) across two fresh environments with exact synthetic events, authenticated object-backed reads, named snapshots, independent clients, bounded recovery and clean teardown. Independent of M2.
- **M4:** Use an explicit Windmill Flow to test transaction-aware incremental and full-refresh Silver, atomic checkpoint publication, deterministic retries, and verified Gold. Native Pipelines are separate research and their outcome does not determine M4. Measure materialization efficiency and freshness separately.
- **M5:** Dedicated logical query service gives correct Gold results to ordinary PostgreSQL client, with basic auth/isolation and measured concurrency.
- **M6:** Synthetic request accepted, prepared, persisted, committed *exactly once in effect* despite retries/source outage; exact source rows and receipts reconcile to request status.
- **M7:** Guided dashboard/runbooks expose all boundaries, failures, and fixture-to-Gold and request-to-commit state.
- **M8:** Repeatable integrated failure/recovery and resource results; open integration risks and suitability conclusions documented.

## Deployment and scope constraints

- One Docker Compose lab on Ubuntu/16GB-class laptop with isolated services/volumes; phase-specific profiles and bounded record volumes.
- Source PG, standalone DuckLake catalog PG, Windmill PG, query-serving PG and request PG are **distinct logical roles**; may share a physical Docker host. No obligation to provision five real EC2 machines.
- Two distinct S3-compatible buckets/namespace+policy: DuckLake-managed files and operational batch artifacts. They may share a local object-store service.
- For standalone analytical debugging, use an independent DuckDB client with access to the PostgreSQL metadata catalog and S3 object storage. The CDC host belongs to the [historical Phase 2 reproduction environment](cdc-consumer.md). Phase 5 validates a dedicated reporting SQL endpoint.
- Operational processing is part of full target **after** analytical path/reporting; source remains final authority. Source writes from write-back are explicitly separate from the one-way CDC extraction.
- Not building real AWS, commercial data, massive scale, voucher redemption, a general distributed ledger, business failover, or an HA/DR platform.
- Do not substitute a different technology silently when a proposed component or interface proves incompatible. Log the experiment and produce an ADR.

## Data contracts and risks

- Bronze stores append-only baseline records, change events and transaction completion metadata. Silver contains materialized current-state replicas and cleaned datasets. Historical reconstruction and replay depend on retained events, certified transaction prefixes and retention of the relevant snapshots. DuckLake snapshot history records lake commits. Source event history records changes represented by the ingestion contract. [Bronze contract](bronze-ingestion-contract.md)
- Validate multi-table readiness from the certified event prefix at a retained DuckLake snapshot.
- Reporting clients do not run arbitrary SQL on catalog metadata PostgreSQL; query service has its own engine and separate S3 access.
- SQL-serving interoperability with RDS cannot be assumed; an external catalog on RDS is a distinct question from installing a custom extension on RDS.
- Pending output file is not a valid operational object; source-side unique batch receipts and transactional writes make replay safe.
- Durable API acceptance must not be lost because a queue publication failed; worker polling or outbox-style repair is required.
- Stale lake-backed eligibility cannot override operational source constraints at commit.

## Research evidence and references

Use [research register](research-questions.md), [experiment template](experiments/TEMPLATE.md), [query-serving plan](query-serving.md) and [async processing plan](async-processing.md). Record versions, commands, data checks, observed metrics and failures. See [roadmap](roadmap.md) for staged tasks and [ticket conventions](issue-conventions.md) for stable IDs.
