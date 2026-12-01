# Local development and engineering guidelines

## Repository validation

From the repository root, use Git, GNU Make, a POSIX shell and its standard tools (including `awk`). The checks run offline and require no Python packages, Docker or environment file.

```sh
make help
make check
```

Stage new files before validation so Git includes them. `make check` runs two targets:

- `make check-whitespace` checks added lines for Git whitespace errors. It compares the Git index with `HEAD` by default and checks tracked unstaged changes against the index. Run `make check BASE=origin/main` after fetching `main` to include your committed branch changes.
- `make check-local-files` checks representative ignored paths, rejects indexed files that match the repository's ignore rules, and requires an indexed `.env.example` with at least one assignment. Every assignment must use a placeholder of the form `<replace-with-name>`. Stage template edits before checking them. Review the staged diff for credentials and generated data under other names.

The [Repository checks workflow](../.github/workflows/repository-checks.yml) runs `make help check` on pull requests to `main` and compares the proposed merge with its first parent, the target branch commit used for that merge. It also runs `sh tests/repository-checks.sh` to exercise the checks in a disposable Git repository. The workflow also runs the [offline unit suite](#offline-unit-tests).

### Ticket 0.5 validation record

Verified on 2026-11-24 against the [GNU Make manual](https://www.gnu.org/software/make/manual/html_node/Phony-Targets.html), [Git ignore rules](https://git-scm.com/docs/gitignore), [Git diff options](https://git-scm.com/docs/git-diff), [GitHub Actions syntax](https://docs.github.com/en/actions/reference/workflows-and-actions/workflow-syntax), and [Ubuntu 24.04 runner software](https://github.com/actions/runner-images/blob/main/images/ubuntu/Ubuntu2404-Readme.md). The workflow uses [checkout v6.0.3](https://github.com/actions/checkout/releases/tag/v6.0.3), pinned to its release commit.

Observed locally with Git 2.43.0 and GNU Make 4.3:

- `make` and `make help` listed the four developer commands. `make check` and `make help check BASE=origin/main` passed both repository checks.
- `git check-ignore -v --no-index .env config/.env.test volumes/source/PG_VERSION artifacts/run.parquet` identified the repository rules for all four paths. `git ls-files --error-unmatch .env.example` confirmed that the template was tracked.
- In a disposable Git repository, the checks rejected trailing whitespace, a force-staged Parquet file and a sample environment assignment with a non-placeholder value.

On 2026-11-25, the review follow-up verified the Git index syntax against [Git diff 2.43.0](https://git-scm.com/docs/git-diff/2.43.0), [Git revision syntax](https://git-scm.com/docs/gitrevisions) and [Git cat-file](https://git-scm.com/docs/git-cat-file). Local verification used Git 2.43.0 and GNU Make 4.3.

- `sh tests/repository-checks.sh` confirmed that the original check accepted a synthetic non-placeholder staged value when the working tree held the clean template. With the fix, the script passed and confirmed distinct rejection diagnostics for that case, staged trailing whitespace hidden by a clean working tree, and a staged template deletion with an untracked replacement.
- The script also confirmed that clean fixtures pass, unstaged trailing whitespace fails, and committed trailing whitespace fails when `BASE` points to the clean commit. `make help check BASE=origin/main` passed on the ticket branch.
- The first hosted review run failed with `fatal: bad object` because the event payload's base SHA was absent from the depth-two checkout after `main` advanced. GitHub documents that checkout uses the [pull request merge commit](https://docs.github.com/en/actions/reference/workflows-and-actions/events-that-trigger-workflows#how-the-merge-branch-affects-your-workflow) by default. The workflow now compares with `HEAD^1`, which resolves to that merge commit's first parent at depth two.

See the ticket 0.5 pull request for the hosted run and its logs.

## Planned runtime host

Ubuntu/Linux Docker Engine + Docker Compose v2, Python 3, Git. Start with a laptop-sized configuration (~16 GB RAM). Use one Windmill worker initially and small fixtures; don't enable all services before prerequisites are validated.

## Proposed environment profiles

- `source`: PostgreSQL 16, generator, source SQL inspection.
- Historical `cdc`: archived DuckPipe runtime for Phase 2 reproduction.
- Proposed `storage`: separate stock catalog, S3 store, embedded loader and independent DuckDB reader.
- `storage`: S3-compatible service with a browser object console.
- `windmill`: Windmill server, scheduler/queue/state PostgreSQL, single worker.
- `reporting`: logically independent PostgreSQL-compatible SQL serving process, catalog/S3 connectivity, synthetic SQL clients.
- `requests`: request API, independent request PostgreSQL, controlled write-back service.
- `batches`: separate S3-compatible operational bucket/namespace, storing prepared CSV/Parquet results.
- `observe`: optional pgAdmin or equivalent, custom diagnostics/dashboard.

These are **planned service groups**, not implemented commands. Compose file/images/ports must be proven and documented in implementation issues.

## Human-first debugging

1. Query source tables and `pg_replication_slots` on the source.
2. Inspect the fixture delivery, retained snapshot and file references. For historical Phase 2 runs, inspect the pinned DuckPipe status API or SQL views.
3. Inspect catalog metadata, snapshots and Parquet objects through independent interfaces.
4. Query Bronze from independent DuckDB.
5. Open Windmill's run view: inspect input, worker logs, pipeline materialisation and failures.
6. Query Gold from an **independent PostgreSQL-compatible reporting endpoint**, verifying both catalog metadata and object-store reads.
7. Inspect durable request statuses, immutable operational S3 artifacts, write-back receipts and the corresponding source records.
8. Query final Gold and validate expected fixture results.

Do not confuse a running container, acknowledged WAL position, presence of an S3 file or successful Windmill status with end-to-end correctness.

## Observability design

Start with pgAdmin (source + standalone catalog + request DB), storage object console (both buckets), SQL-service client logs, Windmill UI and `docker compose logs` / `docker stats`. Later prototype a lightweight Streamlit dashboard aggregating source state, fixture cuts, record-level parity, ingestion-to-Gold timestamps and job run IDs. Do not imply that a dashboard proves multi-table snapshot consistency.

## Reproducibility

- Pin compatible images and Python dependencies; record upstream URLs/dates.
- Use fixed random seed and fixture scenario IDs; keep input and expected outputs versioned as small synthetic files.
- Avoid unbounded concurrency or generating millions of rows on a laptop.
- Test idempotent reset and cleanup using explicitly named disposable volumes; warn before data destruction.
- Keep `.env.example` as a placeholder-only reference. Runtime tickets will document which variables their services consume and when to create a local `.env`.
- Store disposable secrets under `secrets/` or in ignored local environment files. Keep services in named Docker volumes as specified in the [local runtime design](local-runtime-design.md). Put local volume exports under `volumes/` and generated experiment outputs under `artifacts/`. Commit only small intentional synthetic inputs and expected results, plus redacted evidence in experiment records.
- Prefer versioned SQL initialization scripts and documented migration paths rather than hand-edited databases.

## Version compatibility checkpoint

Before coding, independently verify: the standalone PostgreSQL catalog roles and exact client extension builds; S3-compatible service compatibility; DuckDB DuckLake extension catalog URI syntax; Windmill release/edition and Pipeline feature availability. Record versions in an ADR or experiment, and do not copy untested snippets from old chat discussions.

## Test hierarchy

Put service-free tests under `tests/unit/`. Put service-dependent tests under `tests/integration/` and add an explicit `make test-integration` target when the relevant disposable local profile and its prerequisites are available. Document exact commands and fixture expectations in the tickets that add those suites.

- Unit: fixture expectations and exact comparison. Future generator tests cover inputs, outputs and deterministic event sequence.
- Integration: synthetic fixture through the loader, catalog to object store, independent DuckDB read, Windmill to lake, remote SQL endpoint to catalog/S3, request API to request DB to S3 to write-back.
- Invariant: row-level data equality, updates/deletions, expected aggregated results.
- Failure: loader process loss, replay, delayed flush, killed transformation worker, reporting service/catalog/S3 outage, source outage during write-back, crash after commit before acknowledgement.
- Benchmarks: lag, sizes, memory, CPU, runtime (measurement, not premature acceptance thresholds).

See the [Phase 1 source gate](source-gate.md) for the Docker-dependent `make test-integration` procedure and its evidence.

Run `make test-catalog MEDIA=/mnt/lake-media` inside the leased disconnected guest
for the Phase 3 standalone catalog smoke. See the [staging and runtime
procedure](standalone-catalog.md#stage-and-reproduce).

### Offline unit tests

Use CPython 3.12.3 (the exact CI pin) and GNU Make from the repository root. The suite uses standard-library `unittest` and runs without package installs, network access or services. Set `PYTHON` to select a local interpreter when `python3` resolves to a different version.

```sh
python3 --version
make test-unit
# Or supply your CPython 3.12.3 executable.
make test-unit PYTHON=/path/to/python3.12
```

The [v1 / seed 42 expectations](../tests/fixtures/v1/expected.json) hold the complete checkpoint rows, including both customers' reporting expectations. To use the oracle in a later verification suite, load the expected checkpoint with `load_expectations()[step]` from `tests.fixture_oracle`. Pass it and the observed relation-to-rows mapping to `compare_checkpoint`, or use `compare_rows` for a single relation. Supply row mappings with integer keys and cents, preserved nulls and UTC ISO 8601 timestamps in `YYYY-MM-DDTHH:MM:SSZ` form at fixture precision. Preserve unexpected fractional seconds in observations so they surface as discrepancies. Keep every observed row in the iterable so duplicate keys can be detected. Comparison returns an empty list on equality or a list of diagnostics by relation, key and column. Invalid or duplicate keys stop matching for the affected relation.

See the [fixture audit and offline experiment](experiments/EXP-003-fixture-oracle.md) for the arithmetic and example diagnostics.

## Development workflow

Start each approved ticket on a dedicated branch from current `main`. Run the repository checks and inspect the staged diff before pushing. Open a focused PR against `main` with the stable ticket ID, GitHub issue link, exact commands, observed results and relevant research questions. Leave merging to the maintainer after review and validation. Follow the [project management conventions](project-management.md) for board status and phase milestones.

## Logical deployment vs physical AWS

Docker services simulate independent EC2 runtime/trust boundaries. A separate reporting SQL service and asynchronous processing system are **required logical PoC components**, but they do **not** require actual separate AWS EC2 instances on the local host. Windmill analytical and operational workers may be different groups on the same Windmill runtime. Document any intentional physical colocation.

A single local S3-compatible storage server can host **two distinct buckets** (DuckLake Parquet vs operational batch artifacts). Keep permissions/paths distinct. Database roles are separate: source, standalone catalog, Windmill state, query-serving, and operational requests. Do not mix operational pending-job writes into catalog metadata.

## Synthetic end-to-end scenarios

- Synthetic order events → embedded DuckDB → append-only Bronze → deferred Silver/Gold → independent SQL reporting endpoint.
- A client submits a synthetic token-generation request while the source is offline; worker persists prepared output and request status; source returns; write-back commits once; exact source receipts reconcile with request status.
- Crash after source commits but before request DB acknowledgement; retry verifies source-side batch receipt and does not duplicate output.
- Query-serving service restarted without modifying the lake or catalog; clients reconnect and obtain correct Gold values.

Follow [phase definitions](roadmap.md), [issue numbering](issue-conventions.md), [query-serving](query-serving.md), and [asynchronous processing](async-processing.md).
