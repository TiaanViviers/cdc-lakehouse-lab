# Research question register

Status vocabulary: **OPEN**, **DOC-VERIFIED**, **EXPERIMENT-VERIFIED**, **BLOCKED**, **DISPROVEN**. All questions below start **OPEN** until independently supported; examples of official features do not prove this exact deployment.

Each experiment must report setup, version, hypothesis, procedure, expected result, *actual* output, artifacts, conclusion and remaining uncertainty. Use [the experiment template](experiments/TEMPLATE.md).

## Phase 0 evidence and status

Ticket 0.1 documented remote-source registration (R01), the catalog and object-store interfaces (R06–R07, R09), worker and Pipeline features (R10–R11), and remote catalog FDW support (R17). R22 has pinned candidate request-store prerequisites. All eight lab questions remain **OPEN** at their stated acceptance conditions. The original remote CDC plan used stock PG16 and a digest-pinned DuckPipe PG18 image. Its bundled catalog-format constraint applied to the historical path. See the [compatibility matrix](compatibility-matrix.md) and [source and registry evidence](experiments/EXP-001-component-compatibility.md).

Ticket 0.2 specifies proposed local boundaries and validation for R07 and R15 in the [local runtime design](local-runtime-design.md). Both remain **OPEN**: neither S3 client behavior nor the metadata, Parquet and compute paths have been observed in the lab.

[Phase 0 closeout](phase-0-closeout.md) specifies the fixture and verification protocol. **All R01–R28 remain OPEN at their full acceptance conditions after the Phase 1 closeout.** Record partial evidence with the relevant question before changing its status.

| ID | Question | Experiment / evidence | Acceptance condition |
| --- | --- | --- | --- |
| R01 | Does remote DuckPipe successfully capture a PG16 source? | Reproducible container setup and documented replication handshake | Source changes replicated without installing DuckPipe on source |
| R02 | How is initial snapshot taken? | Seed rows before registration; observe state and snapshot result | Row-level source/Bronze parity after snapshot |
| R03 | How are commits, updates and deletes applied? | Controlled multi-transaction fixture | Correct final rows including deleted IDs |
| R04 | How do source slots and DuckPipe LSNs progress? | Capture `pg_replication_slots`, DuckPipe status across commits | Explain observed checkpoint/ack relationships from evidence |
| R05 | What happens during CDC interruption and catch-up? | Stop consumer, generate events, restart | Recovery demonstrated; lag/WAL retention measured |
| R06 | How does object storage interact with catalog? | List Parquet files, inspect metadata/snapshots after writes | Independent client sees consistent table |
| R07 | Does configured S3-compatible backend work with each component? | Verify credentials, paths, multipart/read/write behavior | Files persist; external reads succeed |
| R08 | Can catalog and DuckPipe host be separated? | Compare colocated vs remote supported configuration | Supported integration observed or limitation documented |
| R09 | Can an independent DuckDB reader attach and read the same shared lake? | Attach exact shared catalog, query values | Correct independent read |
| R10 | Can Windmill read the exact same DuckLake? | Worker job using shared catalog | Correct read without copying to another lake |
| R11 | Can Windmill Pipelines materialise safely into shared catalog? | Controlled Bronze → Silver → Gold, rerun, snapshots | Outputs correct; writer conflicts/limitations recorded |
| R12 | How are dependencies detected and triggered? | Change upstream asset externally and via Windmill | Document which downstream steps actually trigger |
| R13 | Can a consistent multi-table cutoff be established? | Cross-table transaction + delayed consumer scenario | Consistency contract demonstrated or unsolved risk stated |
| R14 | What happens during transformation failure/retry? | Controlled worker termination and rerun | No silently corrupt final Gold state |
| R15 | What is the role of catalog, S3 and worker compute? | SQL profiling and resource metrics | Trace metadata and Parquet read paths |
| R16 | Is human observation sufficient? | Reproduce an event across UIs, logs and queries | Documented walkthrough identifies each stage |
| R17 | Can a separate PostgreSQL-compatible SQL endpoint query remote DuckLake Gold? | Query Gold from `psql` via a `pg_ducklake` candidate with external catalog + S3 | Exact results match independent DuckDB |
| R18 | Which SQL dialect/driver features are supported by the reporting interface? | Real PostgreSQL driver queries, error handling, parameterized queries | Supported/unsupported client behaviours recorded |
| R19 | Can query-serving isolation enforce least-privilege read-only access? | Separate SQL roles and scoped S3/catalog credentials | Gold readable, protected schemas/writes rejected |
| R20 | How does serving behave with multiple clients? | Reproducible concurrent queries, p50/p95 + CPU/RAM observations | Correctness and measured capacity, no implied SLA |
| R21 | What happens when reporting, catalog or S3 services fail? | Stop individual service, query/restart | Failure and recovery semantics documented |
| R22 | Can client requests be accepted durably while the source is down? | Source stopped, submit synthetic job, inspect request DB | Request retained with unique ID, no false completion |
| R23 | When should an async worker read Gold, and what if it is stale? | Self-contained vs versioned Gold input and commit-time source validation | Reproducible correctness/rejection rules |
| R24 | Can prepared batches be retained independently in S3? | Write immutable CSV/Parquet object + checksum + request DB reference | Object/references validated, retries safe |
| R25 | Can write-back produce idempotent source-side effects? | Duplicate delivery and crash-after-source-commit test | No duplicate effects; durable source receipts |
| R26 | How do operational jobs recover from worker, request DB, or S3 failures? | Inject failures at acceptance, generation, artifact and commit | Status reconciliation and replay policy documented |
| R27 | Does separate request processing isolate preparation from source workload? | Source unavailable/slow scenarios, bounded source writes | Prep continues where inputs allow; commits wait |
| R28 | Does write-back flow back through one-way CDC without a feedback loop? | Commit test batch, inspect Bronze and source counts | Correct final state, no reverse replication / recursion |
| R29 | Can stock PostgreSQL serve a standalone DuckLake metadata catalog? | Fresh disposable catalog and independent pinned clients | Exact format, roles and persistent shared attachment verified |
| R30 | How do independent DuckLake sessions commit, conflict and isolate readers? | Coordinated multi-table commits, rollback, retained reads and writer conflicts | Exact atomic versions and measured conflict outcomes |
| R31 | What maintenance and recovery preserve reachable DuckLake data? | Compaction, expiration, orphan handling and matched restore under faults | Exact retained/current data, bounded recovery and growth |
| R32 | Can deterministic Bronze events establish a replayable synthetic prefix? | Explicit baseline and transaction markers, duplicate/incomplete schedule and independent oracle | Exact events, certified prefix and exact replay in retained snapshots |
| R33 | Does deferred materialization improve resource use at acceptable freshness? | Immediate vs scheduled Windmill materialization of identical events | Exact output in both modes and measured compute, memory, files, catalog work, storage and freshness |

## Phase 1 source evidence

[Phase 1 closeout](phase-1-closeout.md) verifies the technical source gate. The bare-workstation preflight blocked startup and the disconnected guest passed on the actual bridge after both firewall rule families were installed. Stock PostgreSQL 16.16 exposed bounded logical WAL and an empty publication and slot baseline. A scoped peer authenticated via SCRAM and a sentinel survived source container recreation. This is source evidence for R01, R04, R05 and R16. [EXP-002](experiments/EXP-002-source-isolation.md) · [EXP-004](experiments/EXP-004-source-profile.md)

[Ticket 1.4](experiments/EXP-003-fixture-oracle.md) validated the offline expected rows, both customer aggregates and mismatch detection for R02, R03 and R13. The three questions remain **OPEN**. Initial snapshot parity, applied changes and cross-table visibility still require observations of the source and downstream systems.

[Ticket 1.3](experiments/EXP-005-source-schema.md) verified source schema and grants, preservation on repeat bootstrap, and guarded cleanup and rollback on PostgreSQL 16.16 in the isolated ticket 1.2 environment. R02, R03 and R13 remain **OPEN** pending workload execution and downstream comparisons.

[Ticket 1.5](experiments/EXP-006-source-runner.md) exercises S00–S04 against the independent row and report oracle. This provides a verified S00 source baseline for R02 and source-side evidence of inserts, updates and deletion for R03. A separate reader observed the S04 business rows and receipt together after commit and exact S03 before commit and after forced rollback (R13). The same receipt persisted across a clean source restart (R25). All four remain **OPEN** at their full acceptance conditions. The next measurements include downstream parity and cutoff behavior and ambiguous-outcome replay.

Ticket 1.6 verified exact S04, A-only and S05 visibility from an independent source session while two disjoint PostgreSQL transactions followed a bounded A-before-B commit schedule. A pre-commit timeout preserved S04, and a fault after A committed left exact A-only state. Reset and replay from fresh S04 reproduced S05. R03 and R13 remain **OPEN** at their downstream acceptance conditions. [S05 experiment](experiments/EXP-016-source-overlap.md)

[Ticket 1.7](experiments/EXP-008-source-replay.md) verified source-side S04 receipt replay, including runner loss before and after commit, overlapping delivery, payload mismatch and an unavailable receipt lookup. All ordered row, timestamp, report and receipt comparisons matched the independent expectations. R03 and R25 remain **OPEN** at full scope. Phase 6 owns operational write-back evidence.

[Ticket 1.8](experiments/EXP-009-phase-1-source-gate.md) reproduced the complete technical source gate on three fresh isolated PostgreSQL volumes, including a repeat after the preceding guests shut down. R02 gains an exact seeded source baseline. R03 gains independent keyed parity through inserts, updates, deletion, overlap and replay. R04 and R05 gain bounded WAL settings, labeled publisher observations and a confirmed empty replication baseline. R13 gains S04 atomic visibility and the ordered S05 intermediate states. R16 gains a reproducible read-only S04 and receipt walkthrough. R25 gains repeated single-effect fixture replay and explicit unknown outcomes. **All seven research questions remain OPEN** at their full acceptance conditions, including downstream snapshot parity, slot acknowledgement and retention, consumer recovery, lake cutoffs, end-to-end inspection and operational write-back.

## Phase 2 source and artifact review

[EXP-010](experiments/EXP-010-phase-2-candidate-review.md) confirms the pinned transport requests PG16-supported pgoutput protocol 1, and that remote onboarding creates and changes source objects. The upstream loopback coverage skips snapshot and update/delete. R01–R05 remain **OPEN** for TCP/SCRAM capture, snapshot/WAL correctness, applied DML, feedback semantics and bounded restart. R13 remains **OPEN** for actual multi-table snapshots and apply visibility. A pinned initializer expects format 0.4, while actual format, durable local files, external catalog and reader compatibility were unverified for R06, R08 and R09 at planning. R16 remains open for the broader walkthrough, and R25 for operational write-back.

## Phase 2 evidence and status

[EXP-020](experiments/EXP-020-phase-2-cdc-gate.md) reconciles the independent publisher, connector and exact-row evidence. Scope each verification to the pinned stock PG16.16 publisher and separate PG18.4 DuckPipe consumer with local DuckLake.

| Question | Status | Evidence and remaining scope |
| --- | --- | --- |
| R01 | **EXPERIMENT-VERIFIED** | The scoped publisher and separate consumer replicated the fixed fixture over the isolated TCP bridge. Source preloads are empty. |
| R02 | **EXPERIMENT-VERIFIED** for held initial copy | Four serial initial copies and temporary slot release produced exact S00. A separate controlled COPY overlap previously produced exact S01. Three EXP-020 trials missed the S01 insert by the same deadline. Initial COPY with concurrent writes remains blocked at the tested boundary. |
| R03 | **EXPERIMENT-VERIFIED** for held post-copy checkpoints | The held source and Bronze checkpoints match the oracle through S05. Sampled and retained views exclude aborted changes in the tested schedules, and exact S03 excludes deleted item 102. The repeated COPY-overlap miss blocks claims that concurrent onboarding preserves all committed effects. Partial versions also disprove source-transaction atomicity in Bronze. |
| R04 | **EXPERIMENT-VERIFIED** | Feedback, restart span, apply and visibility are traceable separately. The sparse-table control explains the minimum-per-table stall. Operational mitigation of sustained WAL growth remains unresolved and blocks M2. |
| R05 | **EXPERIMENT-VERIFIED** within retained WAL | Graceful restart, preserved-volume replacement and a bounded consumer SIGKILL recovered exact current state on the original slot under their tested schedules. Crossing the retention cap rejected reconnect and required a new snapshot. Buffered-but-not-durable and host/publisher loss remain open. |
| R06 | **OPEN** | Local DuckLake 0.4 metadata and inline rows were observed. A scoped flush produced and verified local Parquet references. Shared object-store consistency remains unverified. |
| R08 | **OPEN** | Colocated catalog and local lake data persist on the consumer volume. Separation of the catalog from the writer remains unverified. |
| R09 | **OPEN** | Consumer-local embedded and PostgreSQL SQL reads verified the same Bronze lake. Independent DuckDB process attachment to that lake remains unverified. |
| R13 | **OPEN** | Explicit partial catalog versions disprove commit-atomic Bronze visibility. The first exact named version at a held, independently verified source checkpoint is usable while retained. Continuous-source cutoffs remain unverified. |
| R16 | **OPEN** | A read-only walkthrough traces an S04 source commit through publication, slot, sender, worker and direct Bronze rows. Downstream stages in the full walkthrough remain open. |

## 2.10 closeout assessment

**M2 unmet.** R02 general concurrent COPY remains **BLOCKED**. EXP-023 corrected the witnessed equality case in a candidate and demonstrated a separate slot-initialization miss. R03 retains exact held values and tested recovery results. EXP-022 reproduced the sparse stall, including exact same-slot recovery under its delayed-flush control. R04/R05 safe advancing feedback and steady-state retention remain unresolved. No integrated corrective revalidation ran. R08 and the DuckPipe-specific part of R09 remain historical **OPEN** questions. [Final disposition](phase-2-closeout.md#final-disposition)

R13 continuous-source completeness remains **OPEN**. EXP-019's explicit partial versions preclude treating the latest lake snapshot as a known complete source boundary. [Cutoff findings](bronze-snapshot-cutoffs.md) · [Synthetic contract](bronze-ingestion-contract.md)

## Phase 3 offline fixture evidence

The synthetic prefix check for R13 and R32 is **EXPERIMENT-VERIFIED** for bounded offline views. It held the exact S03 rows while S04 was incomplete and S05-A was already present, then admitted both commits after the last S04 ordinal arrived. Fresh processes reproduced exact ordered events, keyed rows and reports on old and new local views. R13 and R32 remain **OPEN** at their retained-lake acceptance conditions. [Offline fixture and replay evidence](experiments/EXP-027-bronze-fixture.md)

## Active and deferred research

- **Phase 3:** The integrated acceptance gate remains **OPEN**. R29 is verified for the standalone catalog and R06/R07/R09/R15/R30–R32 retain separate integrated acceptance conditions. Upstream stock PostgreSQL attachment and S3 API requirements are **DOC-VERIFIED**. The scoped checkpoints below track runtime evidence. Bronze fixture parity, concurrency and recovery remain separate acceptance conditions. R09 now also tracks the independent standalone path distinctly from historical attachment. [Phase 3 strategy](phase-3-storage-strategy.md)
- **3.2 object-store evidence:** R07 has verified direct SeaweedFS 4.55 path-style SigV4, exact ranges, multipart, bucket-scoped denials and preserved-volume replacement. R15 has verified the isolated object endpoint and reachability boundaries. Both remain **OPEN** at full scope. The later standalone catalog checkpoint records the first DuckLake-managed S3 file. [EXP-026](experiments/EXP-026-seaweedfs-object-operations.md)
- **Phase 4:** R10–R14 and R33 are **OPEN** for the revised stack. An explicit Flow and worker may prove exact transaction-aware publication even if native Pipelines have compatibility or maturity limits. Potential savings from delayed consolidation must be measured. [Roadmap](roadmap.md)
- **Later:** R16–R27 stay in scope for observability, serving and asynchronous processing. R28 is deferred to future CDC. Source-side receipt and operational replay remain testable without CDC. [Accepted decision](decisions/ADR-004-standalone-lakehouse-after-negative-cdc.md)

### Phase 3 artifact checkpoint (3.1)

R29 verified fresh format 1.0 metadata and separate authenticated writer and reader attachments on stock PostgreSQL 16.16. R09 verified both exact rows from a cold CLI process via local Parquet. R06 and R15 observed one physical Parquet file and its separate catalog reference. This checkpoint established the local artifact baseline for the subsequent standalone deployment. [EXP-025](experiments/EXP-025-standalone-ducklake-artifacts.md)


### Phase 3 standalone catalog checkpoint (3.4)

- **R29 — EXPERIMENT-VERIFIED for the standalone catalog.** Stock PostgreSQL 16.16 persisted format 1.0 metadata, scoped roles, catalog identity and snapshots through container replacement. The guarded attachment rejected wrong credentials, an unexpected catalog UUID and a mismatched data root.
- **R06, R07, R09 and R15 — EXPERIMENT-VERIFIED for the shared sentinel.** Independent CLI and Python clients returned the exact rows from DuckLake-managed SeaweedFS Parquet. The experiment separately inspected PostgreSQL metadata and verified signed S3 bytes, range and persisted file digest. The integrated Bronze, concurrent session and operational evidence remains **OPEN** for 3.5–3.8.

[Catalog experiment](experiments/EXP-028-standalone-catalog.md) · [Runtime interface](standalone-catalog.md)

### Phase 3 Bronze ingestion checkpoint (3.5)

- **R06, R07, R09 and R15 — EXPERIMENT-VERIFIED for the Bronze fixture.** The cold
  reader matched the append-only event history through catalog-resolved Parquet.
  Signed listing, full reads and reconstructed byte ranges matched metadata
  paths, sizes and SHA-256. An invalid object identity denied both retained and
  current value reads while authenticated PostgreSQL catalog reads succeeded.
- **R13 and R32 — EXPERIMENT-VERIFIED for retained synthetic Bronze.** Snapshot 7
  still certified S03 despite a visible complete S05-A ahead of missing S04
  ordinals. The last S04 delivery admitted both commits at snapshot 9. The
  duplicate batch and a lost-ack retry preserved the final logical prefix.
  A fresh catalog reproduced all ten legacy batch receipts and the exact cuts
  and checkpoints under its own identity. R13 remains open for continuous-source
  completeness. Phase 4 owns materialized Silver checkpoint publication.

[Bronze experiment](experiments/EXP-029-bronze-loader.md)

### Phase 3 transaction visibility checkpoint (3.6)

- **R30 — EXPERIMENT-VERIFIED for the scheduled standalone transactions.** An
  independent held reader kept its original snapshot across a two-table commit
  and a separate rollback. Two disjoint writes published in order. An overlapping
  update was rejected, and one replay from the winner's snapshot preserved both
  increments and exactly one companion insert.
- **R09 and R15 — EXPERIMENT-VERIFIED for concurrent access with scoped roles.**
  Fresh processes saw complete committed rows and queried every retained probe
  snapshot. Direct PostgreSQL commit metadata and signed Parquet reads established
  the two access paths. A valid S3 identity could still be denied catalog access,
  and the reader roles could not mutate their respective layers.

Source transaction completeness, recovery and Phase 3 gate review retain their
separate acceptance conditions. [Transaction experiment](experiments/EXP-030-ducklake-transactions.md)

### Phase 3 maintenance and recovery checkpoint (3.7)

- **R06 and R07 — EXPERIMENT-VERIFIED for the bounded lifecycle.** Two inline
  rows flushed to one managed Parquet object. Four small files compacted
  into one while retained and current payloads stayed exact. Cleanup
  preserved the full reachability set and signed object hashes. Matched
  restoration recovered the same catalog and object data.
- **R30 — EXPERIMENT-VERIFIED for the pre-commit interruption.** Killing the
  staged writer preserved the published snapshot and hashes. An independent
  read reconciled the result before one replay published the row.
- **R31 — EXPERIMENT-VERIFIED for the quiescent disposable fixture.** Only the
  designated cut expired. Guarded cleanup removed the expected scheduled
  files and the controlled orphan. The catalog, object store and writer
  fault checks recovered within their 60-second bounds. A same-UUID pairing
  from different cuts failed on the missing Parquet, and matched restore
  recovered the earlier exact state. Live backup, host-loss recovery and
  the integrated repeatability gate remain open.

[Maintenance and recovery experiment](experiments/EXP-031-ducklake-maintenance-recovery.md)

### Phase 3 standalone gate repeatability (3.8)

Two fresh disconnected guests reproduced the integrated baseline. The
file-backed Bronze, authorized independent reads and metadata/object
boundary support R06, R07, R09, R15 and R29. Both guests matched exact
retained synthetic event and replay cuts for R13 and R32. The held/cold
reader, concurrent writer and bounded maintenance and recovery evidence
supports R30 and R31 for the tested schedules. The walkthrough provides
the standalone fixture-to-read evidence for R16. Its broader human review
and end-to-end acceptance remain open, as do continuous-source cutoffs
for R13. **M3 passed within the accepted synthetic scope.**
[Evidence index and reviewer walkthrough](experiments/EXP-032-standalone-phase-3-gate.md)

### Phase 3 handover review (3.9)

R06, R07, R09, R15 and R29 have bounded standalone catalog and file-access evidence. R13 and R32 have exact synthetic prefix and replay evidence. R30 and R31 have scheduled transaction, expiration and matched-restore evidence. R16 has a reproducible fixture-to-Bronze walkthrough. The maintainer accepted M3 within the synthetic scope on 2026-12-01. Continuous-source completeness, host-loss recovery and the wider end-to-end walkthrough remain open. [Review and limitations](phase-3-closeout.md)

R10–R12 and R14 remain open for the actual worker, Pipeline, triggers and failed publications. R13/R32 extend to atomic deferred materialization only after a worker demonstrates it. R33 has no paired efficiency/freshness measurement yet. [Proposed tests and ownership](../backlog/phase-4.md)

### Phase 4 runtime admission (4.1)

R10 remains **OPEN** for the shared-lake worker read. The namespace
controls in the isolated 6-vCPU, 5-GiB guest attributed Docker's startup
denial to its default seccomp filter. The approved exact-flag exception
passed a disposable container control with enforcing AppArmor and zero
outer capabilities. Trial J registered one tagged worker, verified the
manual and scheduled results and effective limits, and recovered their
original records after replacing the server and worker. R15 has the
standalone catalog and object data-path evidence and measured worker use.
Trial K captured bridge traffic and off-link denial controls without
observer drops. Trial L identified an external model lookup in the
server namespace and verified no off-link connection. The offline
embedding control and materialization data path remain **OPEN**.
[EXP-034](experiments/EXP-034-windmill-runtime-admission.md)

### Phase 4 offline output contract (4.2)

R13 and R32 gain independent exact expectations for seven Silver and Gold
relations at each certified fixture prefix. The held S03 view, the complete S04
view, the later and replayed cuts, and all four supplemental generations matched
offline. The checker rejected malformed or contradictory input and incorrect
output, including a payment join that doubled item revenue. Deferred lake
publication and replay remain **OPEN**. R33 gains a fixed output parity
criterion and remains **OPEN** for the paired efficiency and freshness
measurements. [Contract](materialization-contract.md) · [Offline experiment](experiments/EXP-035-materialization-oracles.md)
