# EXP-034 — Windmill runtime resource admission

- **Dates** 2026-12-01–02 UTC
- **Research questions** R10, R15
- **Status** Integrated 4.1 acceptance demonstrated in trial M. Maintainer review pending.
- **Issue** [4.1 / #85](https://github.com/TiaanViviers/cdc-lakehouse-lab/issues/85)
- **Operator** Codex
- **Baseline** `97d64e7` for trial E, refreshed against `c73222f` from `main` for subsequent trials
- **Guest runtime revisions** `d475f2c` (trial E), `5604578` (trial G) `4993f94` (trial H), and `4a04bdf` (trial I). See the staged ISO evidence.

## Hypothesis

A single Windmill Community 1.883.0 worker and its dedicated PostgreSQL 18.7
state service can run the same trivial Flow manually and on a schedule in a
disconnected guest. With the catalog and object store available in that
guest, the worker and independent reader should fit within a common resource
envelope. The state volume should retain the original run after both
Windmill containers are replaced.

This ticket covers runtime admission, orchestration and job-state durability.
Bronze remains append-only. The shared-lake worker read belongs to 4.3.
Analytical writes, native Pipelines, real CDC, serving, request processing
and write-back are outside this experiment.

## Resource decision

The original ceiling was **2 vCPU / 2,048 MiB**. The accepted Phase 3 service
and two-client caps total **1.99 CPU / 1,664 MiB**. The existing planning
caps for a Windmill state DB, server and one worker add **3.50 CPU /
2,816 MiB**. Windmill's worker subprocesses share its cgroup. Preserving
both Phase 3 client slots gives **5.49 CPU / 4,480 MiB** before guest overhead.
Even a serialized Flow with just the shared catalog and object store
requires **4.75 CPU / 3,712 MiB** at these caps. The Windmill allowances
are planning values. Lower safe limits have yet to be measured. [Approved
scope](../../backlog/phase-4.md#shared-acceptance-conditions) · [Standalone
caps](EXP-032-standalone-phase-3-gate.md#preconditions-and-verified-documentation)
· [Planning caps](../local-runtime-design.md#laptop-budget-and-startup-sequence)

| Stage | Active client slots | Service and client CPU | MiB |
| --- | --- | ---: | ---: |
| Lake bootstrap, before Windmill | Loader or bootstrap client | 1.62 | 1,280 |
| State migration, lake up and worker stopped | None | 2.75 | 2,176 |
| Deployment dependency job, manual or scheduled Flow | One worker job, zero standalone clients | 4.75 | 3,712 |
| Flow with independent verification | One worker job and one reader | 5.12 | 4,096 |
| Peak with both original client slots reserved | One worker job, one loader and one reader | 5.49 | 4,480 |

The maintainer approved **6 vCPU / 5 GiB** and a disposable **20 GiB**
guest disk on 2026-12-01, subject to host capacity. The model reserves
0.50 CPU and 384 MiB for the guest and Docker, yielding 5.99 CPU /
4,864 MiB. Rounding up to 5 GiB leaves 640 MiB above the container caps.
Retain the no-NIC guest, three internal bridges, separate state volume
and independent reader. The worker-only rule is recorded below. Confirm adequate
host headroom and use the existing exclusive lease. The configured
envelope passes arithmetic. Application working sets and isolation
require guest measurements. The staged images
occupy 2.64 GiB in archives and contain 6.50 GiB of uncompressed layer
tar data before deduplication. The proposed disk leaves margin for the
base OS, image-store metadata, writable layers and free-space reserve.

The separate Phase 4 launcher combines the existing catalog and object
store profiles and independent reader with the Windmill profile. The
[historical lake runner](../../scripts/lake/run.sh) retains its two-vCPU,
2 GiB reproduction gate. [Phase 4 launcher](../../scripts/windmill/launch.sh)
· [Windmill Compose](../../compose.windmill.yaml)

## Configured runtime bounds

| Component | CPU / MiB | PIDs / FDs | Connections, storage and logs |
| --- | --- | --- | --- |
| Phase 3 catalog | 0.50 / 384 | 64 / 256 | 8 PostgreSQL sessions, 4 per login. 192 MiB allocated PGDATA stop, 2 × 1 MiB container logs. |
| Phase 3 object store | 0.75 / 512 | 96 / 256 | One Go processor, 96 MiB allocated data stop, 2 × 2 MiB container logs. |
| Phase 3 client, each of two slots | 0.37 / 384 | 64 / 128 | Two scanner connections, one DuckDB and one upload thread, 128 MB DuckDB memory, zero spill, 8 MiB tmpfs and no container log driver. |
| Dedicated Windmill state PG | 0.50 / 512 | 64 / 256 | 24 sessions, 32 MB shared buffers, 1 MB work memory. 128 MB WAL target and 512 MiB allocated state volume stop. Two 1 MiB logs. |
| Windmill API and scheduler | 1.00 / 768 | 128 / 512 | Pool cap 8, initial pool cap 2. 128 MiB writable-layer stop, two 2 MiB logs. |
| One Windmill worker | 2.00 / 1,536 | 128 / 512 | Pool cap 6, initial pool cap 2. 256 MiB writable-layer stop includes job scratch and cache growth. Two 2 MiB logs. |

Keep swap disabled in the guest and cap container memory plus swap at the
memory limit. Reserve at most two state DB inspection sessions in addition
to the pools and allow for initial pools during startup. Count actual
sessions by role in `pg_stat_activity`. PostgreSQL WAL size is a target.
Sample allocated PGDATA through startup, replacement and shutdown. Reserve
3 GiB free after image expansion and stop on a resource breach, any OOM
event, or monotonic scratch growth across runs. Sample every second during
job windows, including `cpu.max`, `cpu.stat`, `memory.max`, `memory.peak`,
`memory.events`, `memory.swap.max`, `pids.max` and the process FD limit.
Use each actual guest cgroup and identify the job subprocess by its worker.

The six 96 MiB / 0.5 CPU preflight containers run before the services.
They inherit the Engine FD default and the guest has swap disabled.
Provisioning limits for the combined run are
75 s per bridge, 360 s per large image load, 90 s for state health, 150 s
for server migrations and 45 s for a fresh worker heartbeat. Allow up to
20 s per Flow, one poll per second, 80 s to see the next scheduled run
finish, and zero retries. The dependency job, manual run and schedule
are serialized. Set a 20-minute outer guest deadline and 60 s for
cleanup. Preserve failure evidence at the first stop.

## Upstream checks and pins

Checked 2026-12-01 UTC. The Windmill tag's example uses a privileged worker
and opportunistic PID isolation. The candidate uses a nonprivileged UID
1000 worker, drops all container capabilities and requests mandatory
unshare with the documented unprivileged flags. Those flags omit the
private `/proc` mount. The worker startup gate stops on an unshare failure. [Tagged Compose](https://github.com/windmill-labs/windmill/blob/v1.883.0/docker-compose.yml)
· [Isolation options](https://www.windmill.dev/docs/advanced/security_isolation)
· [Tagged worker](https://github.com/windmill-labs/windmill/blob/v1.883.0/backend/windmill-worker/src/worker.rs)

The server and worker use the same image. The tagged source implements
`DATABASE_URL_FILE` and caps the main DB pool through
`DATABASE_CONNECTIONS`. The candidate has a separate PG18 volume mounted
at `/var/lib/postgresql`, with authenticated TCP health. On the API the
HTTP status can be 200 with zero workers, so gate job submission on fresh
registered worker and migration evidence. The detailed endpoint reports
a process-local readiness flag. The tagged worker sets it after worker
initialization. A server-only process can report a healthy database and
zero workers while the flag stays false. Force worker tags
`lab-runtime,dependency` for one worker in group `lab`. Flow deployment
itself enqueues a dependency job. Capture that job and its logs before
submitting the manual and scheduled runs. The probe uses Python's standard
library and stages its interpreter in the Windmill image. The DuckDB
wheel and extensions are staged for the later worker/lake attachment.
[Tagged API schema](https://github.com/windmill-labs/windmill/blob/v1.883.0/backend/windmill-api/openapi-deref.json)
· [Tagged pool](https://github.com/windmill-labs/windmill/blob/v1.883.0/backend/src/db_connect.rs)
· [Tagged Flow deployment](https://github.com/windmill-labs/windmill/blob/v1.883.0/backend/windmill-api-flows/src/flows.rs)
· [Tagged detailed health](https://github.com/windmill-labs/windmill/blob/v1.883.0/backend/windmill-api/src/health.rs)
· [Tagged worker config](https://github.com/windmill-labs/windmill/blob/v1.883.0/backend/windmill-common/src/worker.rs)
· [PostgreSQL 18.7](https://www.postgresql.org/docs/release/18.7/)

| Image | Reviewed OCI index (SHA-256) | Linux amd64 manifest (SHA-256) | Image config (SHA-256) |
| --- | --- | --- | --- |
| `ghcr.io/windmill-labs/windmill:1.883.0` | `f7eda36e78ba3df7ff566ff0a02b9af90d46311fca674b33d20de062efeacd89` | `2034afd2004f01c81ba4cc7457c3524d7fef23469bb49077a6be432ea88b6ac3` | `59354ded59e6ccd627543d09174411f41daa365fbd69ad8566b52c27dae4e92e` |
| `docker.io/library/postgres:18.7-trixie` | `eece53c7c4410fb9c6556a19b8e0f2d61708a5893e2aa0a1e3c716661374ab18` | `32f5fdbf4d27ebe0d4552313126a593400f40b21bff207e43617b2305838bce3` | `71351f08f4be0e8675d0c8c35c7613b37a8e247e1a346e87ae06592cfa6e2b63` |

Docker Hub's live `18.7-trixie` tag returned index
`64c8b0d31e4ab6ea665e8426ea406a94bf52de3c05b3a4a8bf713704eefa9328`.
The reviewed index remained directly retrievable and both indexes selected
the same amd64 manifest. Staging and Compose use the reviewed index.
The Phase 3 source, shared catalog, SeaweedFS, client and DuckDB artifact
pins remain in [EXP-032](EXP-032-standalone-phase-3-gate.md) and
[SHA256SUMS](../../tests/integration/ducklake-artifacts/SHA256SUMS).

The image ships CPython **3.12.16** at
`/tmp/windmill/cache/py_runtime/cpython-3.12.16-linux-x86_64-gnu/bin/python3.12`.
Its containing layer is
`sha256:f696e76357ac3765188e4996c2376cd7c560a7ea6f2f728654b19f0c8ea8a0fb`.
The candidate worker uses that absolute path. The hashes below describe
the staged files. The Flow must independently report the executable hash.

| Artifact | SHA-256 |
| --- | --- |
| `bin/python3.12` | `e74c565bbccaaf3c2ec6527962890418ab6fe740c19129b02ae1b7effc322230` |
| `lib/libpython3.12.so.1.0` | `3d31277a5aba24ba5ac641d048ce09eb267c11678b0a317287621682ae37487b` |
| CPython 3.12 DuckDB 1.5.6 wheel | `bc9619ed7d4ffa117b5155d84b44794366bb6635178d78ed5e13a6024845c757` |
| Uncompressed `ducklake.duckdb_extension` | `ea906a0ffba2dabe96935e8ca19b5214b50640490a27db9139e86c5d369edb64` |
| Uncompressed `postgres_scanner.duckdb_extension` | `6706047a549bbb4b73afe6c81c87df2f6daf863545bf38b8af2fc2d60e501fc3` |
| Uncompressed `httpfs.duckdb_extension` | `ff36e7d2561e21b958c243c6bd5f6a10cfc055a98ea76c0280b94728b57588e2` |

## Reproduce the offline checks

1. Create a private media directory outside the repository. Stage the
   exact Phase 3 bundle using [standalone staging](../standalone-catalog.md#stage-and-reproduce).
   Include both new OCI archives. The stager verifies the raw index, the
   reviewed platform member and every referenced layer and config blob.

   ```bash
   timeout -k 5s 1200s python3 scripts/source/stage-image.py --image windmill "$media/windmill.tar"
   timeout -k 5s 1200s python3 scripts/source/stage-image.py --image windmill-state "$media/windmill-state.tar"
   (cd "$media" && sha256sum -c "$repo/tests/integration/ducklake-artifacts/SHA256SUMS")
   ```

   If an image transfer stops before the archive is written, repeat the
   same clean-run command in a fresh private staging directory. Each run
   retrieves and validates all OCI blobs and the exact reviewed platform.
   The wrapper hash can change with tar timestamps.

   Reproduce the exact interpreter and wheel hashes, secure local loads,
   wrong-build and tampered-signature cases, and API schema validation.
   The observed host dependencies were Python 3.12.3, `jsonschema==4.10.3`
   and jq. Stage the tagged schema on the host before the offline check.

   ```bash
   curl -fsSL --max-time 30 \
       https://raw.githubusercontent.com/windmill-labs/windmill/v1.883.0/backend/windmill-api/openapi-deref.json \
       -o "$openapi"
   bash tests/integration/windmill-runtime/offline.sh "$media" "$openapi" "$scratch"
   ```

2. Render the combined model with the variables documented in
   [.env.example](../../.env.example). For rendering alone, dummy paths and
   synthetic bridge IDs suffice. Keep the rendered model private.

   ```bash
   docker compose --env-file "$render_env" \
       -f compose.storage.yaml -f compose.catalog.yaml -f compose.windmill.yaml \
       --profile storage --profile catalog --profile catalog-client --profile windmill \
       config --format json > "$model"
   python3 tests/integration/windmill-runtime/budget.py < "$model"
   python3 tests/integration/windmill-runtime/budget.py --guest-cpus 6 --guest-mib 5120 < "$model"
   ```

   Expect exit 1 for the original envelope and exit 0 for the approved
   larger envelope. Compose config renders locally without creating containers
   or touching a daemon. The alternative numbers only assess the model.

3. Render the Flow creation payload from the source and fixture. The
   executable hash above is the oracle for the Python step.

   ```bash
   jq --rawfile script tests/integration/windmill-runtime/probe.py \
       '.value.modules[0].value.content = $script' \
       tests/integration/windmill-runtime/flow.json > "$flow"
   make help check BASE=origin/main
   sh tests/repository-checks.sh
   make test-unit
   ```

4. Pack the verified files and the experiment revision for transfer.
   Keep the output ISO outside the media directory.

   ```bash
   curl -fsSL --max-time 30 \
       https://raw.githubusercontent.com/moby/moby/fbf3ed25f893e6ce21336f1101590e40a13934f4/vendor/github.com/moby/profiles/seccomp/default.json \
       -o "$media/docker-29.1.3-seccomp.json"
   python3 scripts/windmill/worker-seccomp.py "$media/docker-29.1.3-seccomp.json" "${scratch}-seccomp.json"
   git archive --format=tar HEAD > "$media/repo.tar"
   (cd "$media" && sha256sum *.tar *.zip *.whl *.gz docker-29.1.3-seccomp.json > SHA256SUMS && sha256sum -c SHA256SUMS)
   xorriso -as mkisofs -quiet -r -J -o "$iso" "$media"
   ```

## Worker namespace gate

**Verified documentation (2026-12-02 UTC).** Windmill CE 1.883.0
(`10a9d3bf89103`) runs the configured unshare flags at startup when
`ENABLE_UNSHARE_PID=true` and aborts if the probe fails. The launcher
wraps supported child commands with the same flags and uses tini when
available. The upstream unprivileged configuration omits `--mount-proc`.
The default Docker Engine 29.1.3 policy only allows `unshare` when the
container has `CAP_SYS_ADMIN`. Its syscall check precedes the Linux
syscall-entry tracepoint. A PID namespace without a new user namespace
requires that capability in the owning user namespace. Ubuntu 24.04 also
restricts unprivileged user namespaces through AppArmor.
[Tagged worker](https://github.com/windmill-labs/windmill/blob/v1.883.0/backend/windmill-worker/src/worker.rs)
· [Child wrapper](https://github.com/windmill-labs/windmill/blob/v1.883.0/backend/windmill-worker/src/common.rs)
· [Moby 29.1.3 policy](https://github.com/moby/moby/blob/fbf3ed25f893e6ce21336f1101590e40a13934f4/vendor/github.com/moby/profiles/seccomp/default_linux.go)
· [Linux syscall entry](https://github.com/torvalds/linux/blob/v6.8/kernel/entry/common.c)
· [Linux namespaces](https://man7.org/linux/man-pages/man7/user_namespaces.7.html)
· [Ubuntu AppArmor](https://documentation.ubuntu.com/security/security-features/privilege-restriction/apparmor/)

**Observed.** In trial G, the default container reported `Seccomp: 2`,
one filter, enforcing `docker-default`, `NoNewPrivs: 1` and zero effective
and bounding capabilities. Its unshare exited EPERM with a syscall exit
event and no entry event. The exact exception produced entry with flags
`0x30000000`, successful exit and a different PID namespace whose first
process was PID 1. Adding `CLONE_NEWNET` or requesting just `CLONE_NEWUSER`
again returned EPERM before entry. The same guest kernel accepted a
PID-only call from guest root and rejected it from native UID 1000 with
zero capabilities. Native UID 1000 with both flags under enforcing
`docker-default`, without the container seccomp filter, succeeded. The
native unconfined UID 1000 call reached the kernel and returned zero
from unshare, then failed writing `uid_map`. AppArmor audited a capability
denial under `unprivileged_userns` in that case. The live kernel had
nonzero user/PID namespace quotas and both Ubuntu userns sysctls enabled.
These controls attribute the original container failure to seccomp and
distinguish it from the separate native AppArmor restriction.
[Bounded trace](../../tests/integration/windmill-runtime/namespace.sh)

**Decision.** The maintainer approved a worker-only seccomp exception in
the disposable VM on 2026-12-02. The runner checks the upstream baseline
hash and generates one syscall rule for argument 0 exactly equal to
`CLONE_NEWUSER | CLONE_NEWPID` (`0x30000000`). The probe changes no other
rule. The worker remains UID 1000 with all outer container capabilities
dropped, enforcing `docker-default`, no-new-privileges and the inherited
container mounts, cgroup and internal network. The job PID/user namespace
does not create a private procfs, filesystem or network. This limits the
trial to the repository's trusted synthetic code. Worker-readable files
are inside the worker trust boundary.
[Profile generator](../../scripts/windmill/worker-seccomp.py)

## Guest procedure

Start from the staged and reviewed Git revision on the host. Supply the
approved Phase 1 guest base in qcow2 format, the packed ISO, its checksum
and a new private evidence directory.

```bash
sha256sum "$iso" > "$iso_checksum"
bash scripts/windmill/launch.sh "$approved_base" "$iso" "$iso_checksum" "$trial"
```

The host launcher holds `/tmp/cdc-lab-vm-runtime.lock` from capacity
preflight through QEMU exit, verified guest poweroff and overlay removal. It checks
the ISO hash, creates a 20 GiB copy-on-write overlay and boots with no
NIC. The NoCloud seed starts a fresh local Docker Engine using the
containerd store and supplies the staged runner from read-only media.
Boot and runtime logs use separate serial channels in the private trial directory. [Launcher](../../scripts/windmill/launch.sh)
· [Guest bootstrap](../../scripts/windmill/boot.sh)

The guest runner verifies media, image IDs, resource arithmetic and an
empty Engine. It preflights the catalog, S3 and Windmill state bridges
with the existing dual-stack checks and installs the scoped IPv4 and
IPv6 firewall rules. It provisions the Phase 3 identities and compares
a guarded independent read with the exact value `42`. The Phase 3
bootstrap creates the catalog metadata and the signed object identity
marker. The Flow has no analytical credentials and makes no lake writes.
[Guest runner](../../scripts/windmill/run.sh)

## State authorization

The PostgreSQL 18.7 bootstrap principal creates the tagged release's
`windmill_user` and `windmill_admin` group roles and two independent
SCRAM logins. The server login owns only the disposable Windmill database
and runs tagged migrations. The worker login assumes Windmill's
`windmill_admin` database role for its direct queue SQL. That role has
broad state access and bypasses row-level security in the dedicated state
database. The worker receives read-only access to the SQLx migration
receipts, which its startup uses to wait for a compatible server. Neither
login has cluster superuser, role creation, database creation or
replication attributes. The bootstrap password is mounted only in the
state DB. The server rejects a wrong password for its own login before
migrating with the valid one.
[Tagged role initialization](https://github.com/windmill-labs/windmill/blob/v1.883.0/init-db-as-superuser.sql)
· [Tagged startup](https://github.com/windmill-labs/windmill/blob/v1.883.0/backend/src/main.rs)
· [Tagged migration wait](https://github.com/windmill-labs/windmill/blob/v1.883.0/backend/windmill-api/src/db.rs)
· [PostgreSQL 18 role attributes](https://www.postgresql.org/docs/18/role-attributes.html)
· [Lab grants](../../config/windmill/state-roles.sql)

Trial G verified server readiness and successful migration receipts with
the non-superuser database owner. It then stopped on the harness's
matching of the unrelated-database connection failure diagnostic. The
trial H observed the expected connection privilege denial. Both logins
were denied access to cluster authentication data, and the worker role
was denied schema DDL, mutation of migration receipts and switching
to `postgres` by SQLSTATE `42501`.
[Grant controls](../../tests/integration/windmill-runtime/state-grants.sh)

## Workload and traffic checks

The Flow scenario verifies an exact fresh worker/group/tag, the deploy
dependency job, an explicitly submitted job and one cron tick. It
checks parent/step linkage, job timestamps, the expected Python hash,
the exact result `42`, and the Python process's PID/user namespaces,
network namespace, cgroup and FD limit against guest observations and the
expected caps. The guest traces IP connect and addressed-send attempts
before routing, including Docker's loopback resolver, and counts packets
from the three bridges and their guest-side ports. It tracks denied
IPv4 and IPv6 controls separately from deployment, manual, schedule and
replacement phases. Separate loopback observers classify workload DNS
questions in the active Windmill server and worker. Each proves it sees
both an internal name and the deliberate external control. The
collectors retain destination counts, names and loss counters without
retaining packet payloads.
After disabling the schedule, it recreates the server and worker and
reconciles original job records and persisted routing against the same
state volume. Each case has a deadline, and failure goes through teardown
and guest poweroff.
[Scenario](../../tests/integration/windmill-runtime/scenario.sh)
· [Flow checks](../../tests/integration/windmill-runtime/flows.py)
· [Kernel probe interface](https://docs.kernel.org/trace/kprobetrace.html)
· [Traffic collector](../../tests/integration/windmill-runtime/traffic.py)

## Expected results and actual observations

| Acceptance condition | Observation |
| --- | --- |
| Admission with lake and reader | The original 2-vCPU, 2-GiB model returned exit 1. Trial E admitted the approved 6-vCPU, 5-GiB, 20-GiB envelope. The guest reported 5,034,500 KiB of RAM (4,916 MiB rounded down), and the peak configured model including its reserve was 5.99 CPU / 4,864 MiB. |
| Pinned supply and artifact integrity | Both new OCI archives and four Phase 3 image archives passed offline and guest verification. Host CPython 3.12.16 returned exactly `42` and the expected interpreter hash. Its staged DuckDB wheel reported `v1.5.6 / 069cc9f9b5` and exact rows `[(42,)]` for the in-memory sum. Signed local builds matched and the tampered-signature and wrong-version controls were rejected. |
| Internal connectivity and egress denial | Trial M passed all three bridge preflights and the actual server, state DB and worker namespace controls over IPv4 and IPv6. Both Windmill loopback observers identified the internal answer and blocked external-name control. During the workload, the only observed questions were for `windmill-db`. All off-link socket attempts came from the explicit denied controls. All service ports remained unpublished. |
| Independent reader | In trial M the guarded DuckLake reader returned exactly `42` with a signed S3 identity before jobs, after jobs and after replacement. The retired bucket bootstrap identity got `403 InvalidAccessKeyId`. Lake writes were limited to lab bootstrap metadata and identity markers. |
| State authentication and server health | Trial M reproduced PostgreSQL `18.7 (Debian 18.7-1.pgdg13+5)` and rejected the server's wrong password before readiness. With the scoped state login it migrated successfully and reported `CE v1.883.0` and a healthy database. Authorization controls verified the separate worker login's queue and migration-receipt grants and the expected denials. |
| Worker registration and process isolation | Trial E stopped at mandatory unshare with EPERM. Trial G isolated Docker seccomp and admitted the exact flags with enforcing AppArmor. Trials H and M registered one v1.883.0 worker in group `lab` under the exact rule. The worker reported `unshare` isolation and exactly `dependency` and `lab-runtime` tags. |
| Job execution and retained history | Trials J and M completed the dependency job and both manual and scheduled Flows on one registered worker. Both Python steps returned exactly `42` with the staged interpreter hash, nested PID/user namespaces, and verified cgroup and FD limits. The schedule was disabled after the observed tick. Replaced server and worker containers returned the same five API job records and persisted routing receipts from the retained state volume. |
| Teardown and lease | Trial M removed containers, volumes, bridges, firewall rules and private state. It reported `PHASE4_RESULT=0`. QEMU exited 0 after kernel powerdown, the launcher removed the overlay, and nonblocking lease reacquisition returned 0. |
| Offline and repository checks | Docker Compose 2.40.3 rendered the expected quotas and isolation options. The Flow payload matched the tagged API schema with `jsonschema 4.10.3`. Repository validation, repository-check self-tests, shell syntax, Python compilation and 76 unit tests passed after refreshing main. |

### Configured caps and observed pre-worker use

These samples are from trial E. Peak memory and PIDs are per container
lifetime at sampling. CPU seconds are cumulative cgroup consumption
through that point. The peaks could occur at different times.

| Component | Effective CPU cap | Effective memory cap MiB | Observed memory peak MiB | Effective PIDs / FDs | Observed peak PIDs | Observed CPU seconds |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Lake catalog | 0.50 | 384 | 74.0 | 64 / 256 | 12 | 3.366 |
| Object store | 0.75 | 512 | 114.0 | 96 / 256 | 13 | 1.480 |
| Windmill state DB | 0.50 | 512 | 173.8 | 64 / 256 | 21 | 4.038 |
| Windmill server | 1.00 | 768 | 122.3 | 128 / 512 | 54 | 0.991 |
| Independent reader | 0.37 | 384 | 33.0 | 64 / 128 | 37 | — |

Swap was zero for all measured guest cgroups. At pre-worker sampling the
guest Docker filesystem had 5,691,236 KiB free, above its 3-GiB stop.
The state volume used 76,204 KiB and the server writable layer used
307,200 bytes. The state SQL sample saw seven connections, including the
inspection session. Host preflight saw 9,599 MiB available before trial E.
During image import, one host sample still had about 4.38 GiB available
and reported swap use. Guest swap remained disabled.

The [bounded runtime excerpt](evidence/EXP-034-guest-admission.txt) and
[checksum](evidence/EXP-034.sha256) capture the launch envelope, recovered
harness failures, image verification, bridge and authentication controls,
effective limits, worker error and teardown. Trial E used Docker Engine
29.1.3, Compose 2.40.3+ds1-0ubuntu1~24.04.1 and guest kernel
6.8.0-147-generic. Trial D stopped on a harness assertion that treated
the worker-local flag as server readiness. Trial E verified the documented
server-only state and kept the registration and isolation gates before
Flow submission.

The first bounded online staging attempts for Windmill and state exited
124 before all layers arrived. A second bounded pass reused only blobs
whose complete SHA-256 matched, re-fetched the incomplete blobs, and produced
both archives. The resulting wrapper hashes were
`0ae858124119a9ce168f747a33dec83026e6569419e3d5d733d69d9b9422bb85`
for `windmill.tar` and
`821a7a8ae83cd5e19c74eed1a354aba7d751cb15095d7341258a7347479583ac`
for `windmill-state.tar`. Wrapper hashes can change on restaging.

### Trial H checkpoint

Trial H admitted the scoped worker and recorded its dependency log, the
manual parent and step receipts, and sampled worker resource use. The
dependency job logged an empty requirements list. The manual step ran as
PID 2 in the new namespace and returned the expected interpreter hash
and value. The observer counted local and denied TCP attempts in both IP
families and the loopback resolver returned one internal A answer and
SERVFAIL for the external-domain control. The capture bound only to the
bridge masters missed intra-bridge IPv4 packets. Updating the capture to
include the guest-side bridge ports addresses that measurement gap.

The observed schedule failure was HTTP 400. The tagged API resolves the
schedule's run identity before persisting it and rejects reserved internal
superadmin identities. It also defaults schedule parsing to legacy cron
when no version is supplied. Trial I explicitly selected cron v2 and the synthetic workspace's
ordinary `g/all` group as the schedule principal. It reproduced the
dependency and manual Flow checks. The API diagnostic identified the
schedule's actual rejection: the configured `lab-runtime` worker tag
was absent from the schedule principal's assignable tags. The follow-up
runner configures `lab-runtime(lab_runtime)` in instance settings and
checks that the tag is visible in `lab_runtime` and absent in `admins`
before deployment. Trial I captured switched IPv4 and IPv6 traffic, then
the observer's drain stayed busy after the schedule failure and the guest
deadline ended the run with packet drops. The launcher verified kernel
poweroff and removed the overlay before the next lease admission. The
follow-up collector stops tracing first and bounds its drain. The
schedule and retained-history checks completed in the next trial.
[Trial H excerpt](evidence/EXP-034-manual-flow.txt)
· [Tagged schedule API](https://github.com/windmill-labs/windmill/blob/v1.883.0/backend/windmill-api-schedule/src/lib.rs)
· [Tagged run identity guard](https://github.com/windmill-labs/windmill/blob/v1.883.0/backend/windmill-common/src/auth.rs)
· [Workspace-scoped worker tags](https://www.windmill.dev/docs/core_concepts/worker_groups#restrict-tags-to-specific-workspaces)

### Trial J workload and recovery checkpoint

The scheduled principal used the workspace-scoped tag and the server
queued the run for the independently predicted tick at
`2026-12-02T07:40:27Z`. The watcher matched exact parent/step links and
timing for the manual and scheduled jobs. The registered worker changed
from `wk-lab-84283890a549-pyKUY` to `wk-lab-33f717b6efb0-ROItp` after
replacement. All five original API records and SQL routing receipts
matched. The independent guarded reader returned exactly `42` before and
after replacement. The worker's highest sampled memory peak was
138,985,472 bytes under the 1,610,612,736-byte cap. Both Python steps
observed that cap, zero swap, 2 CPUs, 128 PIDs and soft/hard FDs of 512.
[Trial J receipts and samples](evidence/EXP-034-job-recovery.txt)

The observer caught both IP families and drained without trace overruns
or pending trace events. It reported 341 packet drops and attributed
controlled socket destinations to unrelated guest processes. These
results left the traffic gate open. Trial K checked socket address
lengths, read explicit connect and sendto addresses before the kernel
copied them, and used a larger bounded ingress buffer. It observed 38
IPv4 and 25,591 IPv6 packets with no packet drops, trace overruns or
pending events. Only the controlled IPv4 and IPv6 denial probes
attempted off-link TCP. The deployment and scheduled windows each had
two Docker-resolver socket events from `tokio-rt-worker`. Socket metadata
establishes the resolver destination. The follow-up trial observes
question names from the actual worker and server loopback interfaces
and requires calibrated, loss-free capture for the workload windows.
Trial L's server loopback observer classified the remaining lookup as
`huggingface.co`. The worker observer recorded its controls and no
non-lab lookup. The observed server lookup did not progress to an
off-link connection. The tagged server initializes the `thenlper/gte-small`
embedding model via `hf-hub` 0.4.3 and retries on failure. The pinned
source reads `DISABLE_EMBEDDING=true` before spawning these background
tasks. The follow-up disables this unused server feature for the offline
trial and retains the same job source, sandbox and network isolation.
[Tagged embedding initialization](https://github.com/windmill-labs/windmill/blob/v1.883.0/backend/windmill-api-embeddings/src/lib.rs)
· [Tagged dependency lock](https://github.com/windmill-labs/windmill/blob/v1.883.0/backend/Cargo.lock)
· [hf-hub 0.4.3 default endpoint](https://docs.rs/hf-hub/0.4.3/src/hf_hub/api/tokio.rs.html)
[Linux 6.8 socket paths](https://github.com/torvalds/linux/blob/v6.8/net/socket.c)
· [Linux 6.8 address structure](https://github.com/torvalds/linux/blob/v6.8/include/linux/socket.h)

### Trial M full offline gate

Trial M repeated the workload and restart on the same approved envelope.
The manual Flow started at `08:03:57.388897Z` and finished at
`08:03:57.576875Z`. The scheduled Flow was queued for `08:04:15Z`,
started at `08:04:15.012552Z` and finished at `08:04:15.122190Z`.
The dependency job and both parent/step pairs routed to the one
registered `lab` worker. Both steps returned `42` using the exact
CPython 3.12.16 executable hash. Each reported a nested PID/user
namespace, the worker's unchanged network namespace and cgroup, limits
of 2 CPUs, 1,536 MiB, zero swap, 128 PIDs and 512 FDs, seccomp filtering
and no-new-privileges. The server and worker were replaced and five
original API records and SQL routing receipts matched.

The dependency log listed no requirements. The only workload DNS
questions were for `windmill-db` during deployment, four in the server
namespace and two in the worker namespace. Both loopback observers
recorded their two controls and zero drops. The bridge observer saw
40 IPv4 and 26,049 IPv6 packets with zero drops, off-bridge packets,
trace overruns or pending events. The explicit control sockets were
the only off-link destination attempts across startup, jobs and
replacement. The disconnected guest passed the offline job gate with
no external fetch. The DNS capture resolves workload questions from the
Windmill service namespaces. The startup and replacement trace records
resolver destinations and off-link attempts.

The highest sampled worker memory peak was 150,695,936 bytes (143.7 MiB),
and its associated cgroup sample recorded 51 peak PIDs and 650,611 CPU
microseconds. The highest sampled independent-reader memory peak was
143,302,656 bytes (136.7 MiB). The reader ran at stage boundaries.
Both configured client slots remain in the concurrent admission budget.
The guest reported `PHASE4_RESULT=0` with verified project teardown,
kernel poweroff, overlay removal and free lease.
[Trial M timestamps, IDs, network and resource evidence](evidence/EXP-034-offline-gate.txt)
· [Evidence checksums](evidence/EXP-034.sha256)

## Interpretation and follow-up

The approved 6-vCPU, 5-GiB, 20-GiB guest supported the pinned server,
restricted state DB identities, one isolated worker and the independent
lake reader under the observed test schedule. The Docker policy
exception is restricted to the exact worker namespace syscall argument.
The resulting process isolation supports the trusted synthetic fixture.
The Flow and PostgreSQL state survived service replacement. Trial M
demonstrates 4.1's technical criteria and the PR remains open for review.

R10 remains **OPEN** for the worker's exact shared DuckLake read in
4.3. R15 retains the standalone catalog and object data-path evidence
and gains bounded worker resource and offline traffic observations.
Reading actual Parquet and measuring the materialization path from the
worker remain open. The 4.3 dependency remains in place for review.
