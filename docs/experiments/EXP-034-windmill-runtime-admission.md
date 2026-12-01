# EXP-034 — Windmill runtime resource admission

- **Date** 2026-12-01 UTC
- **Research questions** R10, R15
- **Status** Blocked at resource admission
- **Issue** [4.1 / #85](https://github.com/TiaanViviers/cdc-lakehouse-lab/issues/85)
- **Operator** Codex
- **Baseline** `97d64e7` from updated `main`, branch `research/4.1-offline-windmill`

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

The approved ceiling is **2 vCPU / 2,048 MiB**. The accepted Phase 3 service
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

**Proposed for maintainer review** — **6 vCPU / 5 GiB** and a disposable
**20 GiB** guest filesystem. The proposed minimum reserve calculation
adds 0.50 CPU and 384 MiB for the guest and Docker, yielding 5.99 CPU /
4,864 MiB. Rounding up to 5 GiB leaves 640 MiB above the container caps.
Retain the no-NIC guest, default container isolation, three internal
bridges, separate state volume and independent reader. Confirm adequate
host headroom and use the existing exclusive lease. The proposal passes
arithmetic. Application fit and isolation remain open. The staged images
occupy 2.64 GiB in archives and contain 6.50 GiB of uncompressed layer
tar data before deduplication. The proposed disk leaves margin for the
base OS, image-store metadata, writable layers and free-space reserve.

Before boot the combined runner needs an approved guest envelope. The
[historical lake runner](../../scripts/lake/run.sh) expressly requires two
vCPUs and at most 2 GiB. Leave that gate intact for Phase 3 reproduction.
The initial Phase 4 candidate configuration is in
[compose.windmill.yaml](../../compose.windmill.yaml). Startup is blocked
pending resource approval and implementation of the combined guest
launcher against that envelope.

## Proposed runtime bounds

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

Run the six 96 MiB / 0.5 CPU isolation probe containers before bringing up
services. Reuse the existing bridge preflight and verify its PIDs, FDs and
zero guest swap. Provisioning limits proposed for the combined run are
75 s per bridge, 360 s per large image load, 90 s for state health, 150 s
for server migrations and 45 s for a fresh worker heartbeat. Allow up to
20 s per Flow, one poll per second, 80 s to see the next scheduled run
finish, and zero retries. The dependency job, manual run and schedule
are serialized. Set a 20-minute outer guest deadline and 60 s for
cleanup. Preserve failure evidence at the first stop.

## Upstream checks and pins

Checked 2026-12-01 UTC. The Windmill tag's example uses a privileged worker
and opportunistic PID isolation. The candidate uses a nonprivileged UID
1000 worker, drops all capabilities and requests mandatory unshare with
the documented unprivileged flags. Those flags omit the private
`/proc` mount. Effective PID isolation, default seccomp/AppArmor
compatibility and access to the staged interpreter require observation.
Stop at worker startup if the guest cannot support those flags and
preserve the exact error. [Tagged Compose](https://github.com/windmill-labs/windmill/blob/v1.883.0/docker-compose.yml)
· [Isolation options](https://www.windmill.dev/docs/advanced/security_isolation)
· [Tagged worker](https://github.com/windmill-labs/windmill/blob/v1.883.0/backend/windmill-worker/src/worker.rs)

The server and worker use the same image. The tagged source implements
`DATABASE_URL_FILE` and caps the main DB pool through
`DATABASE_CONNECTIONS`. The candidate has a separate PG18 volume mounted
at `/var/lib/postgresql`, with authenticated TCP health. On the API the
HTTP status can be 200 with zero workers, so gate job submission on fresh
registered worker and migration evidence. Force worker tags
`lab-runtime,dependency` for one worker in group `lab`. Flow deployment
itself enqueues a dependency job. Capture that job and its logs before
submitting the manual and scheduled runs. The probe uses Python's standard
library and stages its interpreter in the Windmill image. The DuckDB
wheel and extensions are staged for the later worker/lake attachment.
[Tagged API schema](https://github.com/windmill-labs/windmill/blob/v1.883.0/backend/windmill-api/openapi-deref.json)
· [Tagged pool](https://github.com/windmill-labs/windmill/blob/v1.883.0/backend/src/db_connect.rs)
· [Tagged Flow deployment](https://github.com/windmill-labs/windmill/blob/v1.883.0/backend/windmill-api-flows/src/flows.rs)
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

   Verify the interpreter from the packaged layer in private scratch.

   ```bash
   layer=f696e76357ac3765188e4996c2376cd7c560a7ea6f2f728654b19f0c8ea8a0fb
   runtime=tmp/windmill/cache/py_runtime/cpython-3.12.16-linux-x86_64-gnu
   tar -xOf "$media/windmill.tar" "blobs/sha256/$layer" > "$scratch/python.tar.gz"
   printf '%s  %s\n' "$layer" "$scratch/python.tar.gz" | sha256sum -c
   tar --no-same-owner --no-same-permissions -xzf "$scratch/python.tar.gz" -C "$scratch" "$runtime"
   sha256sum "$scratch/$runtime/bin/python3.12" "$scratch/$runtime/lib/libpython3.12.so.1.0"
   "$scratch/$runtime/bin/python3.12" -c \
       'import runpy; print(runpy.run_path("tests/integration/windmill-runtime/probe.py")["main"]())'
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

   Expect exit 1 for the approved envelope and exit 0 for the proposed
   arithmetic. Compose config renders locally without creating containers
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
   git archive --format=tar HEAD > "$media/repo.tar"
   (cd "$media" && sha256sum *.tar *.zip *.whl *.gz > SHA256SUMS && sha256sum -c SHA256SUMS)
   xorriso -as mkisofs -quiet -r -J -o "$iso" "$media"
   ```

## Guest procedure after resource approval

1. Stage the approved combined runner, repository and fixture on hashed
   read-only media. Hold `flock -x /tmp/cdc-lab-vm-runtime.lock` before
   preflight until QEMU has exited after poweroff. Use a fresh overlay,
   `-nic none`, a fresh local rootful Engine with the containerd store and
   cgroup v2, and iptables in both address families. Verify media hashes,
   image platform IDs, empty container/volume inventory and no guest
   default route in either family. Use the [Phase 3 procedure](EXP-032-standalone-phase-3-gate.md#procedure-and-reviewer-walkthrough)
   for the catalog and object bridges under the approved combined
   admission gate. Preserve the shared lake services through the Flow test.
2. Add one more dual-stack internal bridge for state. Install the same
   `INPUT` and inter-bridge `DOCKER-USER` drops in both families as in the
   catalog runner. Run `scripts/isolation/preflight.py --network "$WINDMILL_STATE_ID"`
   on its full ID before service startup. Require positive DNS/TCP across
   peers and independent denials for host, delegated DNS and other
   networks. Prove on-bridge IPv4 and IPv6 reachability, then verify
   forbidden paths from the actual service namespaces before enabling jobs.
3. Use the private environment paths with
   `docker compose --env-file "$guest_env" -p "$project" -f compose.windmill.yaml --profile windmill`.
   Run `up --no-build --pull never -d --wait --wait-timeout 90 windmill-db`
   and confirm authenticated `SELECT 1` and `SHOW server_version`. Use
   fresh SCRAM credentials scoped to the disposable state cluster. Verify
   the migration owner's DB grants and what separate runtime-role grants
   the release supports. Mount URLs only into their intended components.
   Try `up --no-build --pull never -d --wait --wait-timeout 150 windmill-server`
   first with an incorrect server state password. Require authentication
   rejection from PostgreSQL and no ready server. Recreate with correct
   credentials and require `GET /api/version`, `GET /api/health/status?force=true`
   and authenticated `GET /api/health/detailed` to show Community 1.883.0,
   healthy DB and completed migrations. Keep the worker stopped.
4. In a disposable workspace with folder `runtime`, use a temporary
   deployment token stored in a private file. Disable Hub and scheduled
   resource-type sync and inspect the startup logs. Start `windmill-worker`
   with `up --no-build --pull never -d windmill-worker`. Require exactly
   one fresh worker from `GET /api/workers/list?ping_since=30`, group
   `lab` and the two configured tags. Verify isolation startup and the
   job's observed namespace. Capture a bounded connection trace covering
   bootstrap, dependency, manual and scheduled windows. Require local
   peer traffic only and no external DNS/HTTP fetch or job dependency
   installation. Run denial controls outside the job windows.
5. Submit the rendered Flow to `POST /api/w/$workspace/flows/create`,
   observe and verify the dependency job completes from the offline
   interpreter/cache, then submit `{}` to
   `POST /api/w/$workspace/jobs/run/f/f/runtime/offline_probe`. Save the
   returned parent ID. For the schedule, post this body to
   `POST /api/w/$workspace/schedules/create` after the manual run completes.

   ```json
   {"path":"f/runtime/offline_tick","schedule":"0 * * * * *","timezone":"UTC","script_path":"f/runtime/offline_probe","is_flow":true,"enabled":true,"args":{},"tag":"lab-runtime","no_flow_overlap":true}
   ```

   Poll `GET /api/w/$workspace/jobs/list` for the distinct parent with
   `schedule_path=f/runtime/offline_tick` and disable the schedule with
   `POST /api/w/$workspace/schedules/setenabled/f/runtime/offline_tick`
   and `{"enabled":false}` after its first result. For both parents use
   `GET /api/w/$workspace/jobs_u/completed/get/$job_id`, then follow
   `flow_status.modules[0].job` to its child record. Require distinct
   IDs, correct parent and schedule attribution, the same worker and tag,
   and exact `total=42`, Python version and executable digest. Record
   job creation, scheduled, start and completion timestamps from the
   queue and completed records, alongside the cgroup and traffic samples.
6. Record the volume and container IDs. Run
   `up --no-build --pull never -d --force-recreate --no-deps windmill-server windmill-worker`
   with the schedule disabled and the DB volume retained. After both
   health checks, retrieve the original parent and child IDs and compare
   the stored results, links and timestamps. Verify the two container IDs
   changed and the state volume is the same.
7. Use `down --volumes --timeout 25` for the disposable Windmill project
   and the corresponding lake teardown. Verify removal of run-owned
   containers, volumes, bridges, firewall rules and private state before
   unmounting and powering off. Keep the lease and isolation through
   graceful poweroff if any cleanup assertion fails.

## Expected results and actual observations

| Acceptance condition | Observation |
| --- | --- |
| Resource admission, including reader | **Blocked.** The model returned exit 1 under 2 vCPU / 2 GiB. The peak was 5.49 CPU / 4,480 MiB before reserve. The 6 vCPU / 5 GiB model returned exit 0. |
| Pinned supply | Staged the two new OCI archives and the four Phase 3 image archives. Verified selected configs and layers by SHA-256. All six existing DuckDB artifact checksums matched, including the wrong-build control archive. |
| Host artifact compatibility | The extracted CPython 3.12.16 executable returned exactly `42` and the expected hash. The staged wheel ran engine `v1.5.6 / 069cc9f9b5` and returned exactly `(42,)` for `SELECT sum(x) FROM (VALUES (4), (11), (27)) AS t(x)`. Explicit local `LOAD` with unsigned and automatic extension loads disabled verified the signed `ducklake ac7595b0`, `postgres_scanner 318dabb` and `httpfs 4bc690d` builds. |
| Offline checks | Docker Compose 2.40.3 rendered the candidate profile with zero published ports, no privileged containers, explicit limits and pull disabled. The Flow payload passed the tagged OpenAPI request schema. The repository checks and 68 unit tests passed with CPython 3.12.3. |
| Two exact Flow results with tagged worker, process isolation, job dependencies and cgroups | Pending guest execution. No job IDs, queue/start/end times or effective cgroups observed. |
| Authentication failure, peer access and denied egress | Pending guest execution. No wrong-credential, dual-stack or zero-external-fetch result. |
| Job record after replacement and teardown | Pending guest execution. No guest boot or lease acquisition occurred. |

The first bounded online staging attempts for Windmill and state exited
124 before all layers arrived. A second bounded pass reused only blobs
whose complete SHA-256 matched, fetched the remaining bytes, and produced
both archives. The resulting wrapper hashes were
`0ae858124119a9ce168f747a33dec83026e6569419e3d5d733d69d9b9422bb85`
for `windmill.tar` and
`821a7a8ae83cd5e19c74eed1a354aba7d751cb15095d7341258a7347479583ac`
for `windmill-state.tar`. Wrapper hashes can change on restaging.

## Interpretation and follow-up

The approved envelope cannot admit this integrated proposal while
preserving the shared lake and both client slots. This is a bound on the
configured allowances. The working set of a Windmill job in the guest
remains unknown. Review the proposed 6-vCPU / 5-GiB envelope and disk
allowance before scheduling any guest run. R10 remains open for the
worker's shared-lake read. R15 retains its standalone evidence and remains
open for Windmill resource and data-path observations.
