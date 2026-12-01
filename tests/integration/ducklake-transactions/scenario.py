"""Bounded visibility probes for two independent DuckLake client slots."""
import json
from pathlib import Path
import socket
import sys
from time import monotonic, monotonic_ns, sleep

if __name__ == "<run_path>":
    sys.path.insert(0, "/lab")
from tests.fixture_oracle import compare_rows

SCHEMA = "tx_probe"
BALANCES = f"lake.{SCHEMA}.balances"
ENTRIES = f"lake.{SCHEMA}.entries"
TABLES = {"balances": BALANCES, "entries": ENTRIES}

# These expectations are independent of the SQL used to mutate the tables.
ROWS = {
    "seed": ([(1, 100), (2, 200)], [(1, 10), (2, 20)]),
    "commit": ([(1, 125), (2, 200)], [(1, 10), (3, 30)]),
    "partial-commit": ([(1, 125), (2, 200)], [(1, 10), (2, 20)]),
    "partial-rollback": ([(1, 125), (2, -999)], [(1, 10), (3, 30)]),
    "rolled-back": ([(1, 125), (2, -999)], [(3, 30), (99, -990)]),
    "disjoint-a": ([(1, 125), (2, 200), (3, 300)], [(1, 10), (3, 30)]),
    "disjoint-b-local": ([(1, 125), (2, 200)], [(1, 10), (3, 30), (4, 40)]),
    "disjoint-b": ([(1, 125), (2, 200), (3, 300)], [(1, 10), (3, 30), (4, 40)]),
    "conflict-a": ([(1, 132), (2, 200), (3, 300)], [(1, 10), (3, 30), (4, 40)]),
    "conflict-b-local": ([(1, 136), (2, 200), (3, 300)], [(1, 10), (3, 30), (4, 40), (5, 50)]),
    "conflict-retry": ([(1, 143), (2, 200), (3, 300)], [(1, 10), (3, 30), (4, 40), (5, 50)]),
}
COMMITS = ("seed", "commit", "disjoint-a", "disjoint-b", "conflict-a", "conflict-retry")
BARRIER_SECONDS = 12
COORD = Path("/coord")


def require(condition, message):
    if not condition:
        raise AssertionError(message)


def event(label, *, at_ns=None, **details):
    print("Transaction", json.dumps({
        "at_ns": monotonic_ns() if at_ns is None else at_ns, "client": socket.gethostname(), "event": label, **details,
    }, sort_keys=True), flush=True)


def signal(name):
    at_ns = monotonic_ns()
    (COORD / name).touch(exist_ok=False)
    event("signal", at_ns=at_ns, barrier=name)


def wait_for(name):
    deadline = monotonic() + BARRIER_SECONDS
    path = COORD / name
    while not path.is_file():
        if monotonic() >= deadline:
            raise TimeoutError(f"Barrier {name} timed out after {BARRIER_SECONDS}s")
        sleep(0.025)
    event("barrier", barrier=name)


def check_rows(table, expected, actual):
    def keyed(rows):
        return [{"id": key, "cents": cents} for key, cents in rows]

    differences = compare_rows(table, "id", keyed(expected), keyed(actual))
    require(not differences, differences)


def check_view(con, label, version, expected, *, retained=False):
    if not retained:
        observed = con.execute("FROM lake.current_snapshot()").fetchone()
        require(observed == (version,), f"{label}: expected snapshot {version}, got {observed}")
    clause = f" AT (VERSION => {version})" if retained else ""
    tables = {}
    for (name, table), expected_rows in zip(TABLES.items(), ROWS[expected], strict=True):
        rows = con.execute(f"SELECT id, cents FROM {table}{clause} ORDER BY id LIMIT 9").fetchall()
        check_rows(name, expected_rows, rows)
        tables[name] = rows
    event(label, snapshot=version, rows=tables, retained=retained)


def begin_view(con, label, version, expected):
    con.execute("BEGIN")
    check_view(con, label, version, expected)


def read_view(con, label, version, expected):
    begin_view(con, label, version, expected)
    con.execute("COMMIT")


def tag(con, label):
    con.execute("CALL ducklake_set_commit_message('lake', 'issue-71', ?)", [label])


def commit(con, label, version):
    tag(con, label)
    con.execute("COMMIT")
    observed = con.execute("FROM lake.last_committed_snapshot()").fetchone()
    require(observed == (version,), f"{label}: expected commit {version}, got {observed}")
    event("commit", change=label, snapshot=version)


def seed(con, base):
    con.execute(f"""
        BEGIN;
        CREATE SCHEMA lake.{SCHEMA};
        CREATE TABLE {BALANCES} (id INTEGER, cents BIGINT);
        CREATE TABLE {ENTRIES} (id INTEGER, cents BIGINT);
        INSERT INTO {BALANCES} VALUES (1, 100), (2, 200);
        INSERT INTO {ENTRIES} VALUES (1, 10), (2, 20);
    """)
    commit(con, "seed", base + 1)


def visibility(con, base, phase, role):
    old, staged = ("seed", "commit") if phase == "commit" else ("commit", "rolled-back")
    version = base + (1 if phase == "commit" else 2)
    final, current = ("commit", version + 1) if phase == "commit" else (old, version)
    if role == "fresh":
        read_view(con, f"{phase}-fresh", current, final)
        signal(f"{phase}-fresh")
        return
    if role == "reader":
        wait_for(f"{phase}-first-table")
        read_view(con, f"{phase}-fresh-during-write", version, old)
        signal(f"{phase}-first-checked")
        wait_for(f"{phase}-staged")
        begin_view(con, f"{phase}-held-before", version, old)
        signal(f"{phase}-held")
        wait_for(f"{phase}-fresh")
        check_view(con, f"{phase}-held-after", version, old)
        con.execute("COMMIT")
        read_view(con, f"{phase}-released", current, final)
        return

    begin_view(con, f"{phase}-writer-base", version, old)
    if phase == "commit":
        con.execute(f"UPDATE {BALANCES} SET cents = cents + 25 WHERE id = 1")
    else:
        con.execute(f"UPDATE {BALANCES} SET cents = -999 WHERE id = 2")
    check_view(con, f"{phase}-writer-first-table", version, f"partial-{phase}")
    signal(f"{phase}-first-table")
    wait_for(f"{phase}-first-checked")
    if phase == "commit":
        con.execute(f"DELETE FROM {ENTRIES} WHERE id = 2")
        con.execute(f"INSERT INTO {ENTRIES} VALUES (3, 30)")
    else:
        con.execute(f"DELETE FROM {ENTRIES} WHERE id = 1")
        con.execute(f"INSERT INTO {ENTRIES} VALUES (99, -990)")
    check_view(con, f"{phase}-writer-staged", version, staged)
    signal(f"{phase}-staged")
    wait_for(f"{phase}-held")
    if phase == "commit":
        commit(con, phase, current)
    else:
        tag(con, "rolled-back")
        con.execute("ROLLBACK")
        read_view(con, "rollback-writer-after", current, final)


def expect_error(label, error_type, tokens, operation):
    try:
        operation()
    except error_type as exc:
        # Record only checked literals. Raw connector diagnostics can contain credentials.
        if not all(token in str(exc).lower() for token in tokens):
            raise
        event(label, error=type(exc).__name__, diagnostic=tokens)
    else:
        raise AssertionError(f"{label}: operation unexpectedly succeeded")


def conflict_b_write(con):
    con.execute(f"INSERT INTO {ENTRIES} VALUES (5, 50)")
    con.execute(f"UPDATE {BALANCES} SET cents = cents + 11 WHERE id = 1")


def concurrent_writes(con, base, phase, side):
    from duckdb import TransactionException

    version = base + (2 if phase == "disjoint" else 4)
    old = "commit" if phase == "disjoint" else "disjoint-b"
    name = f"{phase}-{side}"
    begin_view(con, f"{name}-base", version, old)
    if phase == "disjoint":
        if side == "a":
            con.execute(f"INSERT INTO {BALANCES} VALUES (3, 300)")
        else:
            con.execute(f"INSERT INTO {ENTRIES} VALUES (4, 40)")
    elif side == "a":
        con.execute(f"UPDATE {BALANCES} SET cents = cents + 7 WHERE id = 1")
    else:
        conflict_b_write(con)

    expected = name if side == "a" else f"{name}-local"
    check_view(con, f"{name}-staged", version, expected)
    signal(f"{name}-staged")
    if side == "a":
        wait_for(f"{phase}-b-staged")
        commit(con, name, version + 1)
        signal(f"{phase}-a-committed")
        return

    wait_for(f"{phase}-a-committed")
    check_view(con, f"{name}-after-a", version, expected)
    if phase == "disjoint":
        commit(con, name, version + 2)
        return

    tag(con, "conflict-b-aborted")
    expect_error("conflict-b-rejected", TransactionException,
                 ("transaction conflict", "another transaction has deleted from it"),
                 lambda: con.execute("COMMIT"))
    # Failed COMMIT ended the transaction. Re-read both tables and verify the
    # winner and the absence of the loser's companion insert before replay.
    begin_view(con, "conflict-retry-base", version + 1, "conflict-a")
    conflict_b_write(con)
    check_view(con, "conflict-retry-staged", version + 1, "conflict-retry")
    commit(con, "conflict-retry", version + 2)


def verify_history(con, base):
    con.execute("BEGIN")
    commits = con.execute("""
        SELECT snapshot_id, commit_message, CAST(changes AS VARCHAR)
        FROM ducklake_snapshots('lake') WHERE snapshot_id > ? ORDER BY snapshot_id LIMIT 7
    """, [base]).fetchall()
    expected = [(base + offset, name) for offset, name in enumerate(COMMITS, 1)]
    require([(version, label) for version, label, _ in commits] == expected, commits)
    event("committed-history", commits=commits)
    for version, label in expected:
        check_view(con, f"retained-{label}", version, label, retained=True)
    check_view(con, "history-current", base + len(COMMITS), COMMITS[-1])
    con.execute("COMMIT")


def permissions(con, config, base):
    from duckdb import Error
    from client import DATA_ROOT, LAKE, PG_DSN
    from probe import request

    version = base + len(COMMITS)
    read_view(con, "reader-authorized", version, COMMITS[-1])
    expect_error("ducklake-reader-write-denied", Error, ("read-only",),
                 lambda: con.execute(f"UPDATE {BALANCES} SET cents = -1 WHERE id = 1"))
    con.execute(f"ATTACH '{PG_DSN}' AS metadata_reader (TYPE postgres, SCHEMA 'lake_meta')")
    metadata = con.execute(
        "FROM postgres_query('metadata_reader', ?)",
        [f"""SELECT snapshot_id, commit_message FROM lake_meta.ducklake_snapshot_changes
             WHERE snapshot_id > {base} ORDER BY snapshot_id LIMIT 7"""],
    ).fetchall()
    expected = [(base + offset, name) for offset, name in enumerate(COMMITS, 1)]
    require(metadata == expected, f"Unexpected PostgreSQL commit metadata: {metadata}")
    event("postgres-reader-authorized", commits=metadata)
    for verb, query in (
        ("delete", f"DELETE FROM lake_meta.ducklake_snapshot WHERE snapshot_id = {version}"),
        ("create", "CREATE TABLE lake_meta.reader_write_denied (id INTEGER)"),
    ):
        expect_error(f"postgres-reader-{verb}-denied", Error, ("permission denied",),
                     lambda: con.execute("CALL postgres_execute('metadata_reader', ?)", [query]))
    con.execute("DETACH metadata_reader")

    [(path, size)] = con.execute("""
        SELECT data_file, data_file_size_bytes
        FROM ducklake_list_files('lake', 'entries', schema => 'tx_probe')
        ORDER BY data_file LIMIT 1
    """).fetchall()
    require(path.startswith(DATA_ROOT) and 8 < size < 1024 * 1024, (path, size))
    key = path.removeprefix(DATA_ROOT)
    data, headers = request("reader can read referenced file", config["s3"], "GET", LAKE, key,
                            headers={"range": "bytes=0-3"}, status=206)
    require(data == b"PAR1" and headers["Content-Range"] == f"bytes 0-3/{size}",
            "Referenced Parquet returned incorrect range bytes")
    event("parquet-read", key=key, size=size, header=data.decode())
    request("reader cannot overwrite referenced file", config["s3"], "PUT", LAKE, key,
            body=b"denial-probe", status=403, code="AccessDenied")
    request("reader cannot delete referenced file", config["s3"], "DELETE", LAKE, key,
            status=403, code="AccessDenied")


def denied_catalog(config):
    from duckdb import Error
    from client import LAKE, MARKER, connect
    from probe import request

    body, _ = request("valid S3 with invalid PostgreSQL login", config["s3"], "GET", LAKE, MARKER)
    require(body == config["catalog_id"].encode(), "Wrong S3 namespace marker")
    expect_error("postgres-authentication-denied", Error, ("password authentication failed",),
                 lambda: connect({**config, "password": "invalid-password-control"}).close())


def run(config):
    from client import connect, verify_limits

    mode, start, *args = sys.argv[1:]
    base = int(start)
    event("start", catalog_id=config["catalog_id"], base=base, mode=mode,
          arguments=args, role=config["role"])
    if mode == "denied-catalog":
        denied_catalog(config)
    else:
        with connect(config) as con:
            if mode == "seed":
                seed(con, base)
            elif mode == "visibility":
                visibility(con, base, *args)
            elif mode == "writers":
                # Bound metadata retries separately from the one application replay.
                con.execute("SET ducklake_max_retry_count = 2")
                con.execute("SET ducklake_retry_wait_ms = 100")
                concurrent_writes(con, base, *args)
            elif mode == "history":
                verify_history(con, base)
            elif mode == "permissions":
                permissions(con, config, base)
            else:
                raise ValueError(f"Unknown transaction probe mode: {mode}")
    verify_limits(observe=True)
    event("end", mode=mode, arguments=args)
