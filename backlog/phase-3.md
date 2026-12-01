# Published Phase 3 backlog — Standalone shared DuckLake

**Objective.** Establish a reproducible, independently accessible DuckLake using a standalone PostgreSQL metadata catalog, S3-compatible object storage and embedded DuckDB clients, populated with deterministic synthetic events. [ADR-004](../docs/decisions/ADR-004-standalone-lakehouse-after-negative-cdc.md) authorizes the direction with M2 unmet. The maintainer approved [PR #65](https://github.com/TiaanViviers/cdc-lakehouse-lab/pull/65) at `38c911945565b01c6ef27f4cafade78487163c37`, merged as `bfbe4bb77b863fd8fa48de8a6f392668ce084eb5`. The nine approved issues are published under [Phase 3 milestone #4](https://github.com/TiaanViviers/cdc-lakehouse-lab/milestone/4) and assigned to [Project 3](https://github.com/users/TiaanViviers/projects/3). Final Phase 2 closure follows review and merge of the publication record.

## Dependencies, ownership and scheduling

**I** dependencies supply an implementation or interface. **R** dependencies supply accepted runtime evidence for the verdict. **G** gates require maintainer approval or review. R dependencies alone can permit offline drafting or testing against the frozen interface. The maintainer approved the Phase 3 plan and authorized publication. 3.9 also requires approval of the eventual Phase 4 plan before publishing its tickets.

| Ticket | I | R | Initial board status | Owns |
| --- | --- | --- | --- | --- |
| 3.1 | — | — | Ready | Artifact manifest, staging and pin verification |
| 3.2 | — | — | Ready | S3 endpoint, bootstrap, bucket and principal interface |
| 3.3 | — | — | Ready | Event fixture, schema manifest and independent contract checks |
| 3.4 | 3.1, 3.2 | 3.1, 3.2 | Backlog | Compose topology, catalog roles, attachment and dataset identity |
| 3.5 | 3.3, 3.4 | 3.2, 3.4 | Backlog | Loader, batch lineage and exact file-backed Bronze read |
| 3.6 | 3.4 | 3.4, 3.5 | Backlog | Independent session and writer/reader transaction harness |
| 3.7 | 3.4 | 3.5, 3.6 | Backlog | Maintenance and recovery harness on disposable copies |
| 3.8 | 3.5, 3.6, 3.7 | 3.1–3.7 | Backlog | Standalone M3 repeatability and final evidence index |
| 3.9 | — | 3.8 verdict | Backlog | Research closeout and Phase 4 review/publication |

3.1, 3.2 and 3.3 can start independently in separate worktrees after publication. 3.2 can stage its probe offline while 3.1 uses the guest. Once 3.4 publishes its interface, the 3.5 loader and 3.6 transaction harness can develop in parallel, then run in dependency order. 3.7 can draft fault scripts against 3.4's interface while the integrated evidence is pending. Interface owners review shared changes before merge. The I/R columns and registry encode precedence. A compact path through the plan is:

```text
3.1 + 3.2 → 3.4 ─┬─ + 3.3 → 3.5 ──┬───────────────→ 3.8 → 3.9
                 └────────→ 3.6 ←──┘ (R only)        ↑
                      3.4 + 3.5 + 3.6 → 3.7 ────────┘
```

Use dedicated worktrees off updated main and the existing **single exclusive `/tmp/cdc-lab-vm-runtime.lock`** for the whole lifetime of any guest. Preserve the 2-vCPU, 2-GiB disconnected guest envelope. Stage versioned artifacts outside the guest. Use sequential guest runs, unique disposable projects, internal bridges, default-unpublished ports, verified IPv4/IPv6 denial and fail-closed cleanup. Before running, record per-service CPU, RAM, connections, threads, request/command timeouts, retries, disk and log limits inside that envelope. Schedule concurrent clients within one guest and cap their total footprint. Stop on a breached bound, retain evidence, and get approval before increasing limits or adding leases. Reuse isolation checks and the deterministic generic oracle. Scoped, temporary local credentials and redacted evidence apply to all tickets. Windmill, real CDC, AWS deployment and legacy catalog migration are excluded for this phase. [Runtime design](../docs/local-runtime-design.md) · [Existing lease conventions](phase-2.md#parallel-development-and-runtime-conventions)

## Verified publication

| Ticket | GitHub issue | Implementation | Runtime evidence | Initial board status |
| --- | --- | --- | --- | --- |
| 3.1 | [#66](https://github.com/TiaanViviers/cdc-lakehouse-lab/issues/66) | — | — | Ready |
| 3.2 | [#67](https://github.com/TiaanViviers/cdc-lakehouse-lab/issues/67) | — | — | Ready |
| 3.3 | [#68](https://github.com/TiaanViviers/cdc-lakehouse-lab/issues/68) | — | — | Ready |
| 3.4 | [#69](https://github.com/TiaanViviers/cdc-lakehouse-lab/issues/69) | [3.1](https://github.com/TiaanViviers/cdc-lakehouse-lab/issues/66), [3.2](https://github.com/TiaanViviers/cdc-lakehouse-lab/issues/67) | [3.1](https://github.com/TiaanViviers/cdc-lakehouse-lab/issues/66), [3.2](https://github.com/TiaanViviers/cdc-lakehouse-lab/issues/67) | Backlog |
| 3.5 | [#70](https://github.com/TiaanViviers/cdc-lakehouse-lab/issues/70) | [3.3](https://github.com/TiaanViviers/cdc-lakehouse-lab/issues/68), [3.4](https://github.com/TiaanViviers/cdc-lakehouse-lab/issues/69) | [3.2](https://github.com/TiaanViviers/cdc-lakehouse-lab/issues/67), [3.4](https://github.com/TiaanViviers/cdc-lakehouse-lab/issues/69) | Backlog |
| 3.6 | [#71](https://github.com/TiaanViviers/cdc-lakehouse-lab/issues/71) | [3.4](https://github.com/TiaanViviers/cdc-lakehouse-lab/issues/69) | [3.4](https://github.com/TiaanViviers/cdc-lakehouse-lab/issues/69), [3.5](https://github.com/TiaanViviers/cdc-lakehouse-lab/issues/70) | Backlog |
| 3.7 | [#72](https://github.com/TiaanViviers/cdc-lakehouse-lab/issues/72) | [3.4](https://github.com/TiaanViviers/cdc-lakehouse-lab/issues/69) | [3.5](https://github.com/TiaanViviers/cdc-lakehouse-lab/issues/70), [3.6](https://github.com/TiaanViviers/cdc-lakehouse-lab/issues/71) | Backlog |
| 3.8 | [#73](https://github.com/TiaanViviers/cdc-lakehouse-lab/issues/73) | [3.5](https://github.com/TiaanViviers/cdc-lakehouse-lab/issues/70), [3.6](https://github.com/TiaanViviers/cdc-lakehouse-lab/issues/71), [3.7](https://github.com/TiaanViviers/cdc-lakehouse-lab/issues/72) | [3.1](https://github.com/TiaanViviers/cdc-lakehouse-lab/issues/66), [3.2](https://github.com/TiaanViviers/cdc-lakehouse-lab/issues/67), [3.3](https://github.com/TiaanViviers/cdc-lakehouse-lab/issues/68), [3.4](https://github.com/TiaanViviers/cdc-lakehouse-lab/issues/69), [3.5](https://github.com/TiaanViviers/cdc-lakehouse-lab/issues/70), [3.6](https://github.com/TiaanViviers/cdc-lakehouse-lab/issues/71), [3.7](https://github.com/TiaanViviers/cdc-lakehouse-lab/issues/72) | Backlog |
| 3.9 | [#74](https://github.com/TiaanViviers/cdc-lakehouse-lab/issues/74) | — | [3.8](https://github.com/TiaanViviers/cdc-lakehouse-lab/issues/73) | Backlog |

GitHub blocked-by links represent implementation prerequisites. Each issue body links its runtime evidence dependencies separately. This allows the offline work described above to proceed after its interface is available. In particular, 3.5 records 3.2 as a runtime prerequisite, as stated in the approved dependency table.

Read-back verified the exact issue titles, label sets, milestone, issue-body links, blocked-by edges and Project 3 status. Closed Phase 2 issues #38–46 and #59–61 are Done. #46 concluded the gate investigation with M2 unmet, #59 completed negative research, #60 closed with an unresolved COPY defect, and #61 was cancelled without revalidation. #47 remains open in Backlog and milestone #3 remains open until the publication record merges. [Transition procedure](../docs/project-management.md#approved-phase-3-publication-and-phase-2-transition)

## 3.1 Verify standalone DuckLake artifact compatibility

**Labels:** `research`, `priority:high`. **Research:** R06, R09, R15, R29. **Scope:** Freeze compatible DuckDB, DuckLake, PostgreSQL and platform artifacts. Shared runtime integration belongs to 3.4.

- Verify the [candidate pins](../docs/phase-3-storage-strategy.md#candidate-pins-and-documented-support), including versioned OCI index and Linux amd64 manifests, wheel and CLI digests, signed extension loads from staged media and effective engine/extension builds in an isolated smoke probe. Confirm the documented attach options and an initialized disposable format 1.0 catalog on stock PG16.16 before accepting the pin. No hosted PostgreSQL analytical extensions or legacy catalog.
- Acceptance evidence includes a repeatable staging manifest with exact identifiers, bounded smoke commands, engine/extension output, actual catalog format and an exact known payload read. Deliberately stage a wrong build in a distinct control and verify rejection. Record mismatches as blocking findings.

## 3.2 Verify authenticated SeaweedFS object operations

**Label:** `research`. **Research:** R07, R15. **Scope:** Service boundary and actual S3 API. DuckLake-managed writes belong to 3.5.

- Stage SeaweedFS 4.55 with the reviewed digests. Bootstrap a persistent disposable service, lake bucket, sibling denial-control namespace and scoped read, write and bootstrap identities. Check authenticated path-style upload, byte-range read, listing, multipart completion and abort, checksums and persistence after recreation. Probe bad credentials, anonymous access, forbidden write and cross-bucket denial.
- Acceptance requires exact bytes and ranges, a matching multipart object hash, no completed object after abort, persisted data with the same volume and explicit observed denial codes. Publish the endpoint/policy contract, API evidence, effective resource limits and teardown results. Use bounded multipart parts and scratch data.

## 3.3 Verify deterministic Bronze fixture records and cuts

**Label:** `feature`. **Research:** R13, R32. **Scope:** Offline generator, manifest and independent checks. Exclude live source, transport emulation and durable Silver.

- Use the checked-in scenario data and independent oracle. Implement the reviewed [v1 event contract](../docs/bronze-ingestion-contract.md) and its baseline, repeated-key, delete, multi-table, rollback, delivery, incomplete-cut and replay cases, including invalid digests/identities and completion-before-data. Check exact ordered events and payloads as well as reconstructed rows and both aggregate reports.
- Acceptance requires byte-repeatable canonical fixture output, an independently verified complete-prefix and exact legacy checkpoint comparison, and explicit negative assertions for conflicting and incomplete deliveries. Retain commands, scenario digests, expected supplemental rows and a bounded input-size contract. No guest needed.

## 3.4 Bootstrap a standalone PostgreSQL DuckLake catalog

**Labels:** `feature`, `priority:high`. **Research:** R06, R09, R15, R29. **Scope:** Reusable standalone Compose/service and client attachment boundary. Full fixture ingestion belongs to 3.5.

- Provision a new stock PostgreSQL database and metadata schema, persistent volumes, health and guard checks. Bootstrap through DuckDB on the internal networks with 3.2's object root and 3.1's pins. Make schema/secret injection reproducible and bootstrap idempotent. Set explicit storage root and roles. Inspect catalog identity, format, metadata ownership and persisted snapshots across container replacement.
- Acceptance requires a clean isolated start using staged media, successful authenticated exact smoke reads and reproducible attachment by separate clients. Wrong credentials and a mismatched catalog identity/root fail closed. Demonstrate no DuckPipe/pg_duckpipe or historical volume dependence, no runtime artifact fetches and documented least-privilege roles. Publish the interface and redacted catalog/role/volume evidence.

## 3.5 Load exact append-only Bronze events into DuckLake

**Labels:** `feature`, `priority:high`. **Research:** R06, R07, R09, R13, R15, R32. **Scope:** One Python loader using embedded DuckDB; no Silver or real CDC.

- Append v1 records in bounded reviewed batches through DuckLake. Record batch digests, identities, deliveries and snapshots. Exercise duplicate and incomplete delivery and replay. Compare exact stored ordered events and complete fixture checkpoints. Verify retained snapshots and the file path using metadata references, signed S3 listing/ranges, matching object digests and an independent cold reader of known file-backed values.
- Acceptance requires exact source fixture event equality and deterministic logical replay, historical/current independent read evidence, and S3 access denial with catalog access still valid. Preserve append-only history throughout. An inline-only read and manually written Parquet cannot satisfy acceptance.

## 3.6 Verify independent DuckLake transaction visibility

**Label:** `research`. **Research:** R09, R15, R30. **Scope:** Independent readers and writers on controlled tables. Bronze stays append-only.

- Run concurrent readers with a deliberately held old snapshot and fresh readers across an atomic two-table commit and rollback. Apply controlled updates and deletes with exact before/after assertions. Run disjoint writers and an overlapping conflicting write with a defined resume/retry policy. Start writers in separate processes and coordinate them with explicit barriers.
- Acceptance requires exact expected old/current rows, no partial committed lake transaction or rolled-back values and no lost updates. Record each conflict and retry or verified serialization, commit IDs and session timeline. Separately deny catalog access with valid S3 identity and mutation with the intended reader roles. Document the resource ceiling and differences between lake atomicity and source completeness.

## 3.7 Verify bounded DuckLake maintenance and recovery

**Label:** `research`. **Research:** R06, R07, R30, R31. **Scope:** Data lifecycle and recoverability within disposable catalog/prefix boundaries.

- Compare an inline control, flush, bounded small-file workload and compaction under the verified version. Retain one historical cut and expire a different designated version on the isolated copy. Verify file reachability, guarded orphan handling and matched catalog/object backup and restore, including a mismatched-state control. Interrupt catalog, object storage and an active writer at identified phases and check recovery or fail-closed outcomes.
- Acceptance requires exact retained/current payloads after each supported operation, explicit rejection of expired/mismatched data, preserved reachable files, bounded elapsed recovery, retries and bytes, and clean teardown. Record commands, fault cuts, snapshot IDs, file/catalog counts and growth, before/after hashes, CPU and memory. No destructive operation on the shared fixture or historical catalog.

## 3.8 Verify the standalone Phase 3 gate

**Labels:** `research`, `priority:high`. **Research:** R06, R07, R09, R13, R15, R16, R29–R32. **Scope:** Review and repeat the documented integrated standalone baseline and bounded fault controls.

- Run the reviewed procedure in two fresh, independently bootstrapped disposable environments using the same exact pins. Record clean preflight, artifact provenance, role denials, event identities, payloads and order against the oracle, and named baseline and later retained versions (aliases mapped to catalog identity and numeric IDs). Require real file references and exact reads from independent processes with no local file fallback.
- Require successful 3.6 concurrency/atomicity and 3.7 maintenance/recovery evidence on the integrated pin, including a bounded fault/recovery witness and independent re-read in each fresh run. Record disk/CPU/memory, logs/catalog views/S3 objects, failure thresholds, disconnection and positively verified cleanup. Include a reviewer walkthrough from fixture generation through exact versioned reads.
- **M3 passes** only when all required checks pass and the maintainer reviews both runs and the linked sub-experiment evidence. Record individual failed criteria and an unmet verdict when evidence is missing or negative. M3 uses synthetic inputs and is independent of M2 and continuous-source CDC.

## 3.9 Review Phase 3 findings and hand over to Phase 4

**Label:** `docs`. **Research:** R06, R07, R09–R16, R29–R33. **Scope:** Final Phase 3 issue. No Phase 4 runtime implementation.

- Review 3.8 and all dispositions, M3 verdict, verified constraints and failures. Update research questions, ADRs, compatibility and operational documentation. Determine whether the verified contract supports Windmill research or needs a separately approved restriction.
- Use the findings to draft and obtain explicit approval of a Phase 4-only backlog focused on Windmill and deferred materialization. After approval create the Phase 4 milestone, publish approved tickets to Project 3 with stable IDs and Ready/Backlog, verify issue and registry records, close the Phase 3 milestone and complete 3.9 last. Preserve evidence and a separate technical gate verdict. [Project workflow](../docs/project-management.md#mandatory-final-transition-issue)
