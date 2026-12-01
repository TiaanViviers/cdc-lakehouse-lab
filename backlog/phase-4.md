# Phase 4 — Windmill orchestration and deferred materialization

**Approved and published under 3.9 (#74).** Milestone **Phase 4 — Windmill transformations**. Maintainer approval at reviewed SHA `7dca2b5cf9b656fae79389954db54cfa83a55687` covers investigation of [ADR-005](../docs/decisions/ADR-005-deferred-materialization.md) and these acceptance tests. It does not certify the worker, native Pipelines or a cost saving.

## Dependencies and parallel work

Dependencies below are required results for completion. At publication put 4.1 and 4.2 in Ready and the remainder in Backlog. Start separate worktrees from updated main. The runtime owner controls Compose, media and the runner. The oracle owner controls expectations independently of transformation SQL.

| Ticket | Requires | Interface owner and parallel work |
| --- | --- | --- |
| 4.1 | — | Runtime and resource admission. Stage candidate artifacts while 4.2 works offline. |
| 4.2 | — | Cut inputs, output schemas and independent oracle. Uses merged Phase 3 fixtures. |
| 4.3 | 4.1, 4.2 | Worker attachment and Flow input. Freeze invocation and evidence format for downstream tickets. |
| 4.4 | 4.3 | Silver/checkpoint transaction. Draft SQL against 4.2 while the worker probe runs. |
| 4.5 | 4.4 | Gold domain SQL and publication. Draft against frozen 4.2 output schemas. |
| 4.6 | 4.4, 4.5 | Fault barriers, retry and stale-job evidence. Prepare schedules offline alongside Gold SQL. |
| 4.7 | 4.3 | Isolated Pipeline probe. Can proceed alongside Silver development. |
| 4.8 | 4.5, 4.6 | Measurement protocol. Prepare instrumentation offline while faults are tested. |
| 4.9 | 4.6, 4.8 | Independent Flow M4 gate. |
| 4.10 | 4.7, 4.9 | Last to complete, including discoveries added during the phase. |

## Shared acceptance conditions

All ticket scopes exclude real CDC, serving, request processing and write-back. Preserve the append-only Bronze contract, artifacts, history and guards. Use the existing exclusive VM lease from preflight through verified poweroff, a disconnected guest, internal-only bridges, unpublished ports and staged, digest-verified media. Serialize all guest work including apparently independent branches. Initial ceiling is 2 vCPU / 2 GiB. Phase 3 already budgeted 1,664 MiB for services plus two clients. The full-lab planning estimates for Windmill alone exceed this guest. Fit is an explicit research question. Before starting integrated services, budget concurrent jobs, CPU/RAM, PID/FD limits, connections, disk/scratch, logs, timeouts and retries including headroom for the guest. Stop on a breached bound or an infeasible sum and seek review. Omitting the shared lake, removing isolation or silently enlarging the guest invalidates the test.

Use temporary scoped principals and disposable volumes. Redact logs, retain only bounded evidence, verify cleanup and lease release. For each ticket record pins, commands, independent expected and actual values, failed controls, job/step IDs where applicable, run times, resource samples and limitations in an experiment record and update its research questions. All commands and SQL requested below are deliverables for future tickets. The existing [fixture procedure](../docs/bronze-ingestion-contract.md) and [gate walkthrough](../docs/experiments/EXP-032-standalone-phase-3-gate.md) are the starting interfaces.

## 4.1 Establish bounded offline Windmill runtime

Research · R10, R15. Stage Community 1.883.0 server and worker and a separate PG 18.7 state service. Record exact OCI index/platform digests and staged interpreter, wheel and extension hashes. Inspect tagged Compose privileges, worker group routing, sandbox and actual job dependencies. Inventory service and client quotas by execution stage, including the independent reader. If a safe integrated budget cannot be justified, deliver the arithmetic and blocker first.

Provide reproducible bootstrap, health, registration and teardown commands. Run a trivial manual and scheduled Flow on one tagged worker, capture parent/step IDs, observed queue/start/end, effective cgroups and zero external fetches. Replace server and worker with retained state and retrieve the original job record. Wrong state credentials must prevent readiness. Verify internal connectivity and denied egress on both IP families before enabling jobs. No analytical writes here.

## 4.2 Specify materialization inputs and independent output oracles

Feature · R13, R32, R33. Publish bounded machine-readable expectations and checks, independently authored from the transformation SQL. Define full source-shaped keyed replicas, grain and exact rows for cleaned Silver, Gold Reporting per customer and one Gold Analytics feature set (proposed: number of payments and sum of paid cents per customer including zero). Specify stable key types, ordering for comparison, null/zero semantics, source-derived timestamps and lineage.

Use the existing legacy, rollback, B-abort, repeated-key and zero-payment fixtures. Regenerate twice and compare bytes. Record exact outputs at baseline, held gap and later complete cuts, including deletes and both customer report rows. Assert independent checks reject a missing key, a duplicate, a wrong value and a payment join that multiplies revenue. Include invalid tuples, conflicting deliveries and unknown schemas. Publish output schemas and expected digests for 4.3–4.9. This task can run entirely offline. Downstream tickets use the [v1 materialization contract](../docs/materialization-contract.md) and its digest register.

## 4.3 Verify a scheduled worker reads a certified Bronze cut

Research · R10, R12, R13, R15. Use the proposed embedded Python/DuckDB path on one worker with explicit external catalog and S3 credentials. Capture executing engine, signed builds, UUID, object root, actual managed file path and signed read. Run a manual Flow and a scheduled Flow. Freeze the complete v1 tuple before downstream dispatch and replay exactly that tuple after another append. A no-change tick must leave the publication state untouched.

Compare exact held and later rows/digests with 4.2 and a cold Phase 3 client. Deny the catalog and S3 independently. Test wrong UUID, wrong generation/digest and an expired version on a disposable copy. Require explicit failure, zero writes and no fallback to current. Document the invocation and lineage fields reusable by 4.4 and 4.7. Check role boundaries with the worker identity and record where object-store credentials permit broader access than SQL roles. Preserve Bronze bytes and receipt history across all transform trials. Record any incompatible native engine separately.

## 4.4 Publish Silver replicas and checkpoint atomically

Feature · R13, R14, R30, R32. Build SQL for the bounded baseline and incremental interval defined by two certified prefixes. In one worker transaction check the predecessor, apply each transaction's unique ordered events, maintain cleaned tables, validate and commit the checkpoint plus lineage. Record input tuple, transform revision and resulting Silver version through its commit receipt. Full refresh and historical rebuild run in a disposable target.

Cold-read every keyed replica, cleaned row and checkpoint at baseline, held S03, completed S04, final and alternate fixture cuts. Require zero oracle differences. Verify early marker/gap and physical duplicate batches cannot move logical state beyond the contiguous prefix. Verify repeated-key order, delete and aborted changes. Rebuilding at the same cut must match incremental output including timestamps. Prove the old version remains readable during and after commit, and intentional rollback leaves zero partial Silver/checkpoint changes.

## 4.5 Publish and verify both Gold domains from Silver

Feature · R11, R13, R14, R16. Implement explicit Flow steps consuming one named Silver version in both domains. Declare the read-visible tables and domain-specific validation before commit. Record Bronze tuple, Silver version, domain revision and output commit identity. Each domain transaction checks its expected predecessor and atomically updates a contested publication record with rows and lineage. Require a non-regressing certified sequence within the same catalog, stream and generation. Reject incompatible identities, divergent digests and stale inputs. Initialize each domain record with a designated bootstrapper. On conflict or unknown commit outcome reconcile the receipt, exact rows, input and revision. An exact retry is a no-op and a superseded or conflicting input fails closed. Cold-read catalog-referenced Parquet in each domain and compare every ordered output row to 4.2.

At S04 require both reporting rows (1,300 and 500 cents) and exact Analytics features. At final require 1,600 and 500 cents with two and one orders respectively. Check the zero-payment case. Inject a domain validation failure while a fresh reader polls known published versions. Require the failing domain's last good rows and lineage throughout, with no bad retained publication. Retry the same input and verify exactly one logical result. Document how a reader identifies independently published domains.

## 4.6 Verify retry and overlapping Flow attempts

Research · R14, R30, R31, R32. Add deterministic barriers around Silver and Gold publication. Kill a worker before commit, interrupt after commit before job acknowledgement, restart with the original input, and submit an older attempt after a newer one. Force two attempts with the same predecessor to overlap in the lake transaction under an explicitly budgeted schedule, or record that overlap proof is blocked. A job queue serializing two submissions proves only the serialized case.

For each Gold domain, hold an old Silver input at a barrier, publish a newer input, then release the old step. Cold readers must observe the newer exact rows and lineage throughout and after the old attempt. Also force old and new transactions to overlap on the same domain predecessor, capture the commit conflict, and reconcile both attempts against the winning record. If the old attempt commits first, the new attempt must advance after reconciliation. If the new attempt commits first, the old attempt must fail closed. Repeat an acknowledged-lost retry and require one logical publication with matching receipt and rows.

Join job/attempt IDs to before/after snapshots and receipts. Require zero partial rows, duplicate logical publications, checkpoint regressions or skipped prefixes. Verify prior exact Gold during failure, matched full output after at most one explicit replay, and fail closed on conflicting receipt or expired input. Preserve elapsed recovery, error, final cold reads and cleanup. Record the supported replay/retention window and manual recovery when it expires.

## 4.7 Characterize native Pipeline publication and triggers

Research · R10, R11, R12, R14. On disposable probe assets in the same external lake, identify exact edition, runner version, attachment and asset identities. Attempt a producer/consumer dependency, then separately issue a Windmill-origin write and a raw Phase 3 loader append. Disable periodic schedules for trigger attribution. Give each event a unique input ID and observe the queue and downstream rows for a predeclared finite window. Include a manual positive control. Record detected, absent-within-window or unsupported per path.

Deliberately fail a data test. Inspect exact reader-visible rows and versions before, during and after failure and record whether a failed candidate became visible. Isolate these writes from canonical Gold. Missing external attachment, unavailable feature or unsafe publication is a reportable negative result. Do not enable Enterprise or use a private managed lake to satisfy this ticket. Core Flow M4 has its own gate.

## 4.8 Measure immediate and deferred materialization on identical input

Research · R16, R33. Replay the same ten legacy batches, digests, immutable fixture and arrival cadence from fresh state. In immediate mode run per eligible prefix advance. In deferred mode consolidate eligible advances at a declared schedule. Freeze schedule interval, deadline, trial count (at least two fresh runs per mode), poll interval, compute limits and the maximum acceptable lab lag before collecting results. Alternate mode order and document warm/cold cache and scheduler jitter.

At each common published cut compare both domain outputs and Silver to 4.2, including the final digest. Separately report skipped intermediate publications. Per run report jobs, retries, cgroup CPU seconds, peak memory, catalog transaction/snapshot deltas, managed file count/bytes, disk growth, queue time and monotonic first-correct-output lag per eligible input (include timeouts). Define lag for a coalesced cut as time to first output covering that prefix. Report raw samples and range, savings or regressions versus immediate, and whether the declared lag target held. Equal results are required. A speedup or storage reduction is a hypothesis.

## 4.9 Verify the integrated Flow materialization gate

Research · R10, R13–R16, R30–R33. From two fresh bounded deployments on the exact accepted worker/lake pins, replay baseline, incomplete and complete cuts via the scheduled explicit Flow, including incremental and full refresh, both Gold outputs and fault/retry controls. Follow one run from retained Bronze receipt through worker/attempt, Silver checkpoint and Gold versions to independent exact rows and actual file access. Preserve repeatable commands, redacted logs and cleanup proof for each run.

Recommend M4 pass only with zero oracle differences in each deployment, correct retention and failure behavior under 4.3–4.6 and the paired measurements from 4.8. Enumerate failed or missing criteria for an unmet verdict. Report the efficiency and freshness outcome, including negative or inconclusive findings. Submit the walkthrough and measured limits for maintainer review.

## 4.10 Review Phase 4 findings and hand over to Phase 5

Docs · R10–R16, R33. Complete last. Review all dispositions, and record the independent 4.7 Pipeline result separately from the Flow M4 verdict, including negative or inconclusive findings. Review measured trade-offs and new discoveries. Reconcile architecture, compatibility, operational docs, research register and ADRs. If the evidence supports investigating independent serving, draft Phase 5 only, including access to both catalog and Gold Parquet. Record blockers or restrictions for decision.

Obtain explicit approval of the next backlog and stable IDs. Only then create the milestone, publish the approved bodies and dependencies, verify registry mappings, milestone assignment and Project 3 Ready/Backlog, and close Phase 4 with its handover last. Follow the [project workflow](../docs/project-management.md#mandatory-final-transition-issue).

## Publication record

On 2026-12-01 the maintainer accepted M3 within the verified standalone synthetic Bronze scope, with M2 unmet, and separately approved ADR-005 and the complete Phase 4 plan at reviewed SHA `7dca2b5cf9b656fae79389954db54cfa83a55687`. PR #84 merged as `a830d4248a148914613594bd22902900087ead05`. These decisions authorize research and do not establish Windmill compatibility.

[Phase 4 milestone #5](https://github.com/TiaanViviers/cdc-lakehouse-lab/milestone/5) contains the following open tickets. Read-back on 2026-12-01 verified each exact title, registry labels, milestone, native blocked-by edges and Project 3 status.

| Ticket | GitHub issue | Project status | Blocked by |
| --- | --- | --- | --- |
| 4.1 | [#85](https://github.com/TiaanViviers/cdc-lakehouse-lab/issues/85) | Ready | — |
| 4.2 | [#86](https://github.com/TiaanViviers/cdc-lakehouse-lab/issues/86) | Ready | — |
| 4.3 | [#87](https://github.com/TiaanViviers/cdc-lakehouse-lab/issues/87) | Backlog | 4.1, 4.2 |
| 4.4 | [#88](https://github.com/TiaanViviers/cdc-lakehouse-lab/issues/88) | Backlog | 4.3 |
| 4.5 | [#89](https://github.com/TiaanViviers/cdc-lakehouse-lab/issues/89) | Backlog | 4.4 |
| 4.6 | [#90](https://github.com/TiaanViviers/cdc-lakehouse-lab/issues/90) | Backlog | 4.4, 4.5 |
| 4.7 | [#91](https://github.com/TiaanViviers/cdc-lakehouse-lab/issues/91) | Backlog | 4.3 |
| 4.8 | [#92](https://github.com/TiaanViviers/cdc-lakehouse-lab/issues/92) | Backlog | 4.5, 4.6 |
| 4.9 | [#93](https://github.com/TiaanViviers/cdc-lakehouse-lab/issues/93) | Backlog | 4.6, 4.8 |
| 4.10 | [#94](https://github.com/TiaanViviers/cdc-lakehouse-lab/issues/94) | Backlog | 4.7, 4.9 |

Read-back used `gh issue list --state all --limit 500 --json number,title,url,labels,milestone`, `gh api repos/TiaanViviers/cdc-lakehouse-lab/issues/NUMBER/dependencies/blocked_by` for every ticket, and `gh project item-list 3 --owner TiaanViviers --limit 300 --format json`. The reviewed ticket bodies and common resource conditions were copied to the issues. The registry records the verified issue numbers.

Phase 2 milestone #3 remains open with zero open and 13 closed issues, while its handover #47 is closed and on the board as Done. This is an outstanding administrative discrepancy. Phase 3 milestone #4 and #74 remain open until this publication record is reviewed, merged and verified. After merge, recheck the issue records and board, close milestone #4, then complete #74 last and verify the final state.
