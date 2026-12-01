# EXP-025 — Standalone DuckLake artifact compatibility

- **Date** 2026-12-01 UTC
- **Research questions** R06, R09, R15, R29
- **Issue** [3.1 / #66](https://github.com/TiaanViviers/cdc-lakehouse-lab/issues/66)
- **Baseline** `003d935`, with the probe on `research/3.1-ducklake-artifacts`
- **Software** Linux amd64, CPython 3.12.3, DuckDB 1.5.6, DuckLake format candidate 1.0, stock PostgreSQL 16.16-bookworm. SeaweedFS 4.55 was included in registry verification.

## Hypothesis

The pinned DuckDB wheel and CLI can load all three matching signed extensions offline, initialize a clean format 1.0 catalog on stock PostgreSQL and read the same exact payload through separate processes. DuckDB rejects the separately staged DuckLake extension built for 1.5.1.

## Preconditions and verified documentation

On 2026-12-01, upstream documentation for DuckDB 1.5 confirmed default verification against built-in signing keys and binding of extension binaries to DuckDB version and platform. CLI release metadata and PyPI artifact metadata supplied the two client hashes. The pinned DuckLake initializer defines format 1.0. DuckLake documents the PostgreSQL catalog URI and explicit `DATA_PATH`, read-only attachment and migration options. The runtime checks establish behavior of the pinned build. [DuckDB 1.5 extension distribution](https://duckdb.org/docs/1.5/extensions/extension_distribution) · [DuckDB 1.5.6 release](https://github.com/duckdb/duckdb/releases/tag/v1.5.6) · [PyPI 1.5.6 artifact metadata](https://pypi.org/pypi/duckdb/1.5.6/json) · [Pinned initializer](https://github.com/duckdb/ducklake/blob/ac7595b0a1305bea3d4cfaca763b0ce964c763a2/src/storage/ducklake_initializer.cpp) · [DuckLake attachment](https://ducklake.select/docs/stable/duckdb/usage/connecting)

The QEMU/KVM guest uses the existing lab base with a fresh overlay, 2 vCPUs, 2048 MiB RAM, no NIC and read-only ISO. The guest lifetime is covered by the exclusive `/tmp/cdc-lab-vm-runtime.lock`. PostgreSQL and the client network namespace are single-homed on the same isolated IPv4/IPv6 bridge. Docker port publishing is disabled. The guest client drops to UID/GID 65534 and authenticates to PostgreSQL using temporary writer/reader credentials. A root-only directory protects the bootstrap secret in the guest filesystem, with a read-only bind mount to PostgreSQL. Before opening DuckDB, the actual client process checks that opening the bootstrap file returns a permission error. PostgreSQL metadata and the local data path are disposable tmpfs storage.

| Component | Limits |
| --- | --- |
| Isolation fixtures | Existing preflight limits of 0.5 CPU, 96 MiB, 64 PIDs each, sequential with respect to the artifact workloads. 75 s outer cap, positive controls followed by denial tests. |
| PostgreSQL | 0.75 CPU, 384 MiB, 64 PIDs, 8 connections, 32 MB shared buffers, 1 MB work memory, parallel query workers and replication disabled, 192 MiB PGDATA, 8 MiB WAL segments, 16/32 MB min/max WAL targets. Health polled up to 30 times and logs rotated at 1 MiB with two files. |
| DuckDB client | 0.75 CPU, 384 MiB, 64 tasks, 1 DuckDB thread, 2 scanner connections, 128 MB DuckDB memory limit, no spill, 8 MiB Parquet mount, 75 s service lifetime and 25 s per CLI invocation. PostgreSQL connect/statement/lock timeouts 3/5/3 s. |
| Namespace carrier and run | Carrier 0.1 CPU, 32 MiB and 16 PIDs, no logging. 12 s Docker command limit, 90 s per image load and 360 s overall. Host artifact downloads use a 90 s transfer timeout. Probe client and query checks run once. |

## Procedure and expected results

1. Use the [staging and guest runbook](../../tests/integration/ducklake-artifacts/README.md). The online `verify_oci.py` hashes the versioned index returned by each registry tag and the exact manifest selected by its Linux amd64 descriptor. On the read-only ISO, verify the six downloads against the [staging manifest](../../tests/integration/ducklake-artifacts/SHA256SUMS) and the two OCI archive transfer checksums.
2. Use the existing isolation preflight immediately before database startup. Expect local peer TCP/DNS to work and host, LAN, VPN and delegated DNS paths to be denied, with positive controls reachable from their own networks.
3. Run the [bounded smoke](../../tests/integration/ducklake-artifacts/run.sh). Load matching extensions through explicit paths with autoload, auto-install and unsigned extensions disabled. Expect both engines to report the same build, platform and extension builds. The writer uses an explicit metadata schema, data path, disabled migration and zero inline rows. The reader attaches independently with `READ_ONLY`, `CREATE_IF_NOT_EXISTS false` and `AUTOMATIC_MIGRATION false`, using the stored path.
4. Compare the actual ordered result to `(17, 'artifact-probe', 2600), (23, 'sentinel', -105)`. Read the physical file count and size and snapshot IDs through DuckLake. Query the stock server directly for version, installed PostgreSQL extensions, the catalog format and data path, and the registered file count.
5. In separate CLI processes, load the 1.5.1 build and a signature-damaged copy of the matching build from distinct directories. Expect exit 1 with the corresponding version and signature rejection messages. Require exit 0 for the overall probe and its cleanup.

## Actual observations

The online registry requests confirmed both versioned index and selected platform digests. GitHub's release API and PyPI's JSON listed the expected CLI and wheel SHA-256 values, which agreed with the hashes computed over the downloaded bytes. All matching extension archives and the separate wrong-build archive matched the pinned checksums. The OCI archive wrappers used for the guest had SHA-256 `0c0a5c57fdf877a81f0930f105bb789f01d4f333e40d025584197fcdc5975366` for `source.tar` and `a5ad58ea45e9e1728b51a72bc2e0bc3e2a33ca4316566faec9932cb0b5f26a13` for `probe.tar`. The registry and extension sources are listed in the [staging runbook](../../tests/integration/ducklake-artifacts/README.md).

| Earlier guest attempts | Observation and correction |
| --- | --- |
| 1 | The initial no-NIC guard rejected the Docker-created `docker0`. The revised check examines hardware interfaces and both default routes. |
| 2 | Docker's unfiltered inspection returned the OCI index ID. Explicit Linux amd64 image inspection returned the selected platform digest on the next run. The revised gate also hashes the staged index and platform manifest. |
| 3 | PostgreSQL rejected a 16 MB WAL minimum with the default 16 MB segment size. Fresh initialization with 8 MiB segments preserves the declared WAL targets. |
| 4–5 | The wheel connected to its in-memory engine but aborted in the signed DuckLake `LOAD` at a 32-task client cap. The pinned DuckDB loader creates one signature verifier thread per 1 MiB of extension content, independent of the SQL thread setting. The three binaries require 35, 21 and 40 verification threads respectively for DuckLake, httpfs and postgres_scanner. The source and failure location identify a task-budget mismatch. The maintainer approved a 64-task client limit for the retry within the same guest CPU and RAM allocation. [DuckDB 1.5.6 signature loading source](https://github.com/duckdb/duckdb/blob/v1.5.6/src/main/extension/extension_load.cpp) |

**Passed.** Fresh guest attempt 6 (`dl31-7433521b`, 08:19:24 UTC) ran Ubuntu 24.04.5, kernel 6.8.0-147-generic and Docker Engine 29.1.3. Both host gateway probes timed out, off-bridge IPv4/IPv6 and VPN paths returned `ENETUNREACH`, and delegated DNS returned `ESERVFAIL`. Positive peer and target controls returned their expected markers. IPv4 and IPv6 firewall ordering passed. Ports were unpublished.

| Check | Actual result |
| --- | --- |
| Engine identity | Wheel on CPython 3.12.3 and CLI both reported `v1.5.6 / 069cc9f9b5 / linux_amd64`. |
| Explicit signed loads | Both showed `ducklake ac7595b0`, `httpfs 4bc690d` and `postgres_scanner 318dabb` loaded. `NOT_INSTALLED` is the extension inventory's install mode for these explicitly loaded paths. |
| Stock PostgreSQL | `server_version_num=160016`, database `smoke`, eight connections configured, only `plpgsql` installed. Direct SQL confirmed `artifact_meta.ducklake_metadata` held `version=1.0` and the expected scratch data root. |
| Separate reader correctness | Read-only CLI with the reader login returned exactly `(17, 'artifact-probe', 2600), (23, 'sentinel', -105)`. Snapshots were 0, 1 and 2. DuckLake and direct PostgreSQL each reported one file reference. The DuckLake size and physical Parquet size were both 511 bytes. |
| Wrong-build and signature controls | Distinct CLI invocations each returned 1. The first reported the 1.5.1 build versus the running 1.5.6 engine. The second reported an invalid or missing signature with unsigned extensions disabled. |
| Operational sample and cleanup | PostgreSQL sampled at 108.2 MiB of 384 MiB and eight PIDs. The idle namespace carrier sampled at 420 KiB and one PID. The probe exited 0, confirmed cleanup and powered down under the held lease. Samples report point-in-time use. |

**Review rerun.** PR #77 review found that the original bootstrap file was readable by the client UID in the guest filesystem. Fresh guest attempt 7 (`dl31-eaf558f7`, 08:28:12 UTC) used the root-only bootstrap directory and demonstrated that the actual smoke client received a permission error when opening the existing secret. The full probe again passed isolation, signed extension loading, both rejection controls, catalog format 1.0, the exact two-row Parquet read and cleanup. It exited 0 and powered down under the same lease. See the redacted rerun transcript below.

## Evidence artifacts and repository checks

- [Curated staging and guest transcript](evidence/EXP-025-observations.txt). Raw serial logs and artifact bytes stay outside Git.
- `make help check BASE=origin/main`, `make test-unit` (50 tests), `sh tests/repository-checks.sh` (five cases), shell syntax checking and Python compilation passed.
- The reproduction instructions identify exact registry and download inputs, safety bounds, the guest fixture and acceptance output. [Runbook](../../tests/integration/ducklake-artifacts/README.md)

## Interpretation and follow-up

**Decision.** Accept the tested Linux amd64 DuckDB 1.5.6 wheel and CLI, the three signed extension builds and stock PostgreSQL 16.16 for the standalone artifact baseline. The 64-task client cap is part of the signed-load evidence. SeaweedFS 4.55 index and manifest provenance are verified for staging.

R29 has direct format and role-scoped attachment evidence. R09 has an independent exact fresh-process read through a local data path. R06 and R15 have separate metadata and local Parquet observations. Acceptance of R06, R09, R15 and R29 remains open for the shared S3-backed path, least-privilege and persistence checks, and the integrated Phase 3 evidence. The local Parquet smoke used a ticket-local two-row sentinel. SeaweedFS API probes belong to #67, canonical Bronze fixtures to #68, and shared catalog/runtime wiring to #69.
