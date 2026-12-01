"""Bounded maintenance probes for the disposable standalone lake."""
from hashlib import sha256
import json
from pathlib import Path
import re
import sys
from time import monotonic, monotonic_ns, sleep

import duckdb

from client import DATA_ROOT, LAKE, MARKER, connect, redact, verify_limits
from probe import put, request, xml

sys.path[:0] = ["/lab", "/lab/tests/integration/bronze-loader"]
from reader import verify_view

SCHEMA = "maintenance"
INLINE = "inline_rows"
SMALL = "small_files"
EPHEMERAL = "expire_only"
ORPHAN = f"{SCHEMA}/{SMALL}/orphan-control.parquet"
INLINE_ROWS = [(1, "inline μ", 42), (2, None, -9)]
SMALL_ROWS = [(11, "first", 100), (12, None, -250), (13, "third", 0), (14, "last", 75)]
WRITER_ROW = (3, "writer replay", -17)
NEWER_ROW = (15, "newer than backup", 88)
EXPIRED_ROW = (99, "expire this cut", 6)
MAX_OBJECTS = 32
MAX_BYTES = 256 * 1024
MAX_FILE_BYTES = 32 * 1024
MAX_CUTS = 32
COORD = Path("/coord")
KEY = re.compile(r"(?:bronze/events|maintenance/(?:inline_rows|small_files|expire_only))/"
                 r"(?:ducklake-[a-f0-9-]+|orphan-control)\.parquet")


def report(event, **fields):
    print("Maintenance", json.dumps({"event": event, "monotonic_ns": monotonic_ns(), **fields}, sort_keys=True), flush=True)


def digest(data):
    return sha256(data).hexdigest()


def json_hash(value):
    return digest(json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode())


def fail_closed(operation, errors, matches, config, label):
    try:
        operation()
    except errors as exc:
        message = redact(str(exc), config)
        assert all(part in message.lower() for part in matches), message
        report(label, error_type=type(exc).__name__, detail=message.splitlines()[0])
    else:
        raise AssertionError(f"{label} unexpectedly succeeded")


def wait_for(name):
    deadline = monotonic() + 12
    while not (COORD / name).is_file():
        if monotonic() >= deadline:
            raise TimeoutError(f"Missing barrier {name}")
        sleep(0.05)


def signal(name):
    (COORD / name).touch(exist_ok=False)


def snapshots(con):
    rows = con.execute("""
        SELECT snapshot_id, author, commit_message FROM ducklake_snapshots('lake')
        ORDER BY snapshot_id LIMIT ?
    """, [MAX_CUTS + 1]).fetchall()
    assert 0 < len(rows) <= MAX_CUTS, rows
    tagged = {tag: cut for cut, author, tag in rows if author == "issue-72"}
    return [cut for cut, _, _ in rows], tagged


def commit(con, tag):
    con.execute("CALL ducklake_set_commit_message('lake', 'issue-72', ?)", [tag])
    con.execute("COMMIT")
    cut, = con.execute("FROM lake.last_committed_snapshot()").fetchone()
    report("commit", tag=tag, snapshot=cut)


def table(name):
    return f"lake.{SCHEMA}.{name}"


def insert(con, name, row):
    con.execute(f"INSERT INTO {table(name)} VALUES (?, ?, ?)", row)


def rows(con, name, version=None):
    at = "" if version is None else f" AT (VERSION => {int(version)})"
    return con.execute(f"SELECT id, details, cents FROM {table(name)}{at} ORDER BY id LIMIT 12").fetchall()


def exact(con, name, expected, version=None):
    actual = rows(con, name, version)
    assert actual == expected, (name, version, expected, actual)
    return json_hash(actual)


def file_refs(con, schema, name, version):
    files = con.execute("""
        SELECT data_file, data_file_size_bytes, delete_file
        FROM ducklake_list_files('lake', ?, schema => ?, snapshot_version => ?)
        LIMIT ?
    """, [name, schema, version, MAX_OBJECTS + 1]).fetchall()
    result = {}
    for path, size, delete in files:
        key = path.removeprefix(DATA_ROOT)
        assert path == DATA_ROOT + key and KEY.fullmatch(key), path
        assert delete is None and 8 <= size <= MAX_FILE_BYTES and key not in result, (path, size, delete)
        result[key] = size
    assert len(result) <= MAX_OBJECTS
    return result


def listing(config):
    body, _ = request("bounded lake listing", config["s3"], "GET", LAKE,
                      query={"list-type": "2", "max-keys": str(MAX_OBJECTS + 1)})
    result = xml(body)
    assert result.findtext("IsTruncated") == "false"
    entries = [(entry.findtext("Key"), int(entry.findtext("Size")))
               for entry in result.findall("Contents")]
    files = dict(entries)
    assert len(entries) == len(files) <= MAX_OBJECTS and sum(files.values()) <= MAX_BYTES, files
    assert files.get(MARKER) == len(config["catalog_id"]), files
    for key, size in files.items():
        assert key == MARKER or (KEY.fullmatch(key) and 8 <= size <= MAX_FILE_BYTES), (key, size)
    return files


def read_object(config, key, size):
    data, _ = request("full object GET", config["s3"], "GET", LAKE, key)
    assert len(data) == size, key
    if key == MARKER:
        assert data == config["catalog_id"].encode()
    else:
        assert data[:4] == data[-4:] == b"PAR1", key
    return data


def inventory(config, listed, *, archive=None):
    records = {}
    for index, (key, size) in enumerate(sorted(listed.items())):
        data = read_object(config, key, size)
        if archive is not None:
            (archive / str(index)).write_bytes(data)
        records[key] = (size, digest(data))
    return records


def expected_small(tags, cut):
    count = sum(tags.get(f"small-{i}", cut + 1) <= cut for i in range(1, 5))
    return SMALL_ROWS[:count] + ([NEWER_ROW] if tags.get("newer", cut + 1) <= cut else [])


def check_cuts(con, config, phase):
    ids, tags = snapshots(con)
    init, retained, latest = tags["probe-init"], tags.get("small-2"), ids[-1]
    inline_cut = tags["inline"]
    file_counts = {}
    for kind, cut in (("retained", retained), ("current", latest)):
        if cut is None:
            continue
        version = cut if kind == "retained" else None
        expected_inline = INLINE_ROWS + ([WRITER_ROW] if tags.get("writer-replay", cut + 1) <= cut else [])
        report("payload", phase=phase, cut=kind, snapshot=cut,
               inline_sha256=exact(con, INLINE, expected_inline, version),
               small_sha256=exact(con, SMALL, expected_small(tags, cut), version))
        file_counts[kind] = {
            name: len(file_refs(con, SCHEMA, name, cut)) for name in (INLINE, SMALL)
        }
    assert exact(con, INLINE, INLINE_ROWS, inline_cut) == json_hash(INLINE_ROWS)
    for index, current in ((6, False), (9, True)):
        verify_view(con, config["catalog_id"], "legacy", index, current=current)
    if phase in {"restored", "before-backup"}:
        for cut in (cut for cut in ids if cut >= init):
            inline = [] if cut < inline_cut else INLINE_ROWS
            if tags.get("writer-replay", cut + 1) <= cut:
                inline = inline + [WRITER_ROW]
            exact(con, INLINE, inline, cut)
            exact(con, SMALL, expected_small(tags, cut), cut)
        for index in range(10):
            verify_view(con, config["catalog_id"], "legacy", index)
        report("all-retained-probe-versions", phase=phase, snapshots=[cut for cut in ids if cut >= init])
    return ids, tags, file_counts


def reachable(con):
    ids, tags = snapshots(con)
    result = {}
    for cut in ids:
        tables = []
        if cut >= 1:
            tables.append(("bronze", "events"))
        if cut >= tags["probe-init"]:
            tables += [(SCHEMA, INLINE), (SCHEMA, SMALL)]
        if cut == tags.get("expire-only"):
            tables.append((SCHEMA, EPHEMERAL))
        for schema, name in tables:
            for key, size in file_refs(con, schema, name, cut).items():
                assert result.setdefault(key, size) == size, key
    assert len(result) <= MAX_OBJECTS
    return result


def inspect(con, config, phase, expired=None):
    ids, tags, counts = check_cuts(con, config, phase)
    listed = listing(config)
    refs = reachable(con)
    assert listed.items() >= refs.items(), (phase, refs.keys() - listed.keys())
    if phase == "inline":
        assert counts["current"] == {INLINE: 0, SMALL: 0}
        assert refs.keys() == listed.keys() - {MARKER}
    if phase == "flushed":
        assert counts["current"] == {INLINE: 1, SMALL: 0}
    if phase == "small-files":
        assert counts == {"retained": {INLINE: 1, SMALL: 2}, "current": {INLINE: 1, SMALL: 4}}
    if phase in {"compact", "cleaned", "before-backup", "restored"}:
        assert counts == {"retained": {INLINE: 1, SMALL: 1}, "current": {INLINE: 1, SMALL: 1}}
    if phase == "expirable":
        exact(con, EPHEMERAL, [EXPIRED_ROW], tags["expire-only"])
    if phase in {"expired", "cleaned", "before-backup", "restored"}:
        expired = int(expired)
        assert expired not in ids, ids
        fail_closed(lambda: rows(con, SMALL, expired), (duckdb.Error,),
                    (f"no snapshot found at version {expired}",), config, "expired-version-denied")
    records = inventory(config, listed)
    report("inventory", phase=phase, catalog=config["catalog_id"], snapshots=ids, tags=tags,
           counts=counts, bytes=sum(listed.values()), objects=records, reachable=sorted(refs),
           object_sha256=json_hash(records),
           bronze_sha256=json_hash({key: value for key, value in records.items() if key.startswith("bronze/")}),
           reachable_sha256=json_hash({key: records[key] for key in refs}))


def initialize(con):
    con.execute(f"""
        BEGIN;
        CREATE SCHEMA lake.{SCHEMA};
        CREATE TABLE {table(INLINE)} (id INTEGER, details VARCHAR, cents BIGINT);
        CREATE TABLE {table(SMALL)} (id INTEGER, details VARCHAR, cents BIGINT);
    """)
    commit(con, "probe-init")
    con.execute(f"""CALL lake.set_option('data_inlining_row_limit', '4',
                         schema => '{SCHEMA}', table_name => '{INLINE}')""")
    con.execute("BEGIN")
    for row in INLINE_ROWS:
        insert(con, INLINE, row)
    commit(con, "inline")


def make_small(con):
    for index, row in enumerate(SMALL_ROWS, start=1):
        con.execute("BEGIN")
        insert(con, SMALL, row)
        commit(con, f"small-{index}")


def make_expirable(con):
    con.execute(f"BEGIN; CREATE TABLE {table(EPHEMERAL)} (id INTEGER, details VARCHAR, cents BIGINT)")
    insert(con, EPHEMERAL, EXPIRED_ROW)
    commit(con, "expire-only")
    con.execute(f"BEGIN; DROP TABLE {table(EPHEMERAL)}")
    commit(con, "drop-expire-only")


def expire(con):
    ids, tags = snapshots(con)
    cut = tags["expire-only"]
    assert tags["small-2"] < cut < ids[-1] == tags["drop-expire-only"]

    def expiration(dry_run):
        return con.execute(
            f"SELECT snapshot_id FROM ducklake_expire_snapshots('lake', versions => [{cut}], "
            f"dry_run => {dry_run})"
        ).fetchall()

    assert expiration("true") == [(cut,)]
    assert snapshots(con)[0] == ids
    assert expiration("false") == [(cut,)]
    assert snapshots(con)[0] == [version for version in ids if version != cut]
    report("expiration", dry_run=[cut], expired=cut, retained=tags["small-2"])


def cleanup(con, config):
    """Reconcile a complete listing with all retained file references before deleting anything."""
    refs = reachable(con)
    listed = listing(config)
    assert listed.items() >= refs.items()
    scheduled = listed.keys() - refs.keys() - {MARKER}
    assert len(scheduled) == 5 and all(KEY.fullmatch(key) for key in scheduled), scheduled
    assert all(key.startswith(f"{SCHEMA}/") for key in scheduled)
    assert sum(key.startswith(f"{SCHEMA}/{EPHEMERAL}/") for key in scheduled) == 1
    assert sum(key.startswith(f"{SCHEMA}/{SMALL}/") for key in scheduled) == 4

    def candidates(function, dry_run):
        return {path for (path,) in con.execute(
            f"SELECT path FROM {function}('lake', cleanup_all => true, dry_run => {dry_run})"
        ).fetchall()}

    old = "ducklake_cleanup_old_files"
    orphans = "ducklake_delete_orphaned_files"
    assert candidates(old, "true") == {DATA_ROOT + key for key in scheduled}
    assert candidates(orphans, "true") == set()
    assert ORPHAN not in listed
    source, = [key for key in refs if key.startswith(f"{SCHEMA}/{SMALL}/")]
    put("seed independent orphan", config["s3"], LAKE, ORPHAN, read_object(config, source, listed[source]))
    assert candidates(orphans, "true") == {DATA_ROOT + ORPHAN}
    assert candidates(orphans, "false") == {DATA_ROOT + ORPHAN}
    assert candidates(orphans, "true") == set()
    assert listing(config) == listed
    request("orphan absent", config["s3"], "GET", LAKE, ORPHAN, status=404, code="NoSuchKey")
    assert candidates(old, "true") == {DATA_ROOT + key for key in scheduled}
    assert candidates(old, "false") == {DATA_ROOT + key for key in scheduled}
    assert candidates(old, "true") == set()
    assert listing(config) == {key: listed[key] for key in refs.keys() | {MARKER}}
    report("cleanup", scheduled=sorted(scheduled), orphan=ORPHAN, preserved=sorted(refs.keys() | {MARKER}))


def writer_fault(con):
    con.execute("BEGIN")
    insert(con, INLINE, WRITER_ROW)
    cut = snapshots(con)[0][-1]
    report("writer-staged-before-commit", snapshot=cut, payload_sha256=exact(con, INLINE, INLINE_ROWS + [WRITER_ROW]))
    signal("writer-staged")
    # No release signal exists. Only the operator's SIGKILL completes this case.
    wait_for("writer-must-be-killed")
    raise AssertionError("Writer escaped fault cut")


def writer_replay(con):
    ids, tags = snapshots(con)
    assert "writer-replay" not in tags
    con.execute("BEGIN")
    exact(con, INLINE, INLINE_ROWS)
    insert(con, INLINE, WRITER_ROW)
    commit(con, "writer-replay")
    assert snapshots(con)[0] == ids + [ids[-1] + 1]
    exact(con, INLINE, INLINE_ROWS + [WRITER_ROW])


def storage_fault(con, config):
    cut = snapshots(con)[0][-1]
    signal("storage-attached")
    wait_for("storage-down")
    assert snapshots(con)[0][-1] == cut
    fail_closed(lambda: rows(con, SMALL), (duckdb.HTTPException, duckdb.IOException), ("object-store:8333", "error for http"), config,
                "file-read-during-storage-outage")
    assert snapshots(con)[0][-1] == cut
    report("catalog-readable-during-storage-outage", snapshot=cut)


def catalog_fault(config):
    read_object(config, MARKER, len(config["catalog_id"]))
    fail_closed(lambda: connect(config), (duckdb.Error,), ("unable to connect to postgres", "lake-catalog"),
                config, "catalog-attach-during-outage")


def backup_objects(con, config):
    """Hold a byte-for-byte object backup outside SeaweedFS in the client tmpfs."""
    archive = Path("/tmp/object-backup")
    archive.mkdir()
    ids, _ = snapshots(con)
    listed = listing(config)
    assert listed == {MARKER: len(config["catalog_id"]), **reachable(con)}
    saved = inventory(config, listed, archive=archive)
    report("object-backup", catalog=config["catalog_id"], snapshot=ids[-1],
           object_sha256=json_hash(saved), count=len(saved), bytes=sum(listed.values()))
    signal("object-backup-ready")
    wait_for("restore-objects")
    before = listing(config)
    assert before.items() >= listed.items() and len(before) == len(listed) + 1
    # The operator published exactly one additional snapshot after taking the
    # paired backup. Reconcile the one newer key before clearing the data keys.
    new_ids, tags = snapshots(con)
    new_refs = reachable(con)
    assert new_ids == ids + [tags["newer"]] and set(before) - {MARKER} == new_refs.keys()
    for key in sorted(before.keys() - {MARKER}):
        request("clear disposable data key", config["s3"], "DELETE", LAKE, key, status=204)
    assert listing(config) == {MARKER: listed[MARKER]}

    for index, (key, (size, checksum)) in enumerate(sorted(saved.items())):
        data = (archive / str(index)).read_bytes()
        assert (len(data), digest(data)) == (size, checksum), key
        if key != MARKER:
            put("restore backed-up data key", config["s3"], LAKE, key, data)
    assert listing(config) == listed
    assert inventory(config, listed) == saved
    report("object-restore", object_sha256=json_hash(saved), count=len(saved), bytes=sum(listed.values()))


def mismatch(con, config, expected_tip):
    ids, tags = snapshots(con)
    assert ids[-1] == tags["newer"] == expected_tip + 1
    listed = listing(config)
    refs = reachable(con)
    [missing] = refs.keys() - listed.keys()
    assert listed.keys() - refs.keys() == {MARKER}
    assert missing in file_refs(con, SCHEMA, SMALL, tags["newer"])
    assert missing not in file_refs(con, SCHEMA, SMALL, expected_tip)
    request("newer referenced file absent", config["s3"], "GET", LAKE, missing,
            status=404, code="NoSuchKey")
    fail_closed(lambda: rows(con, SMALL), (duckdb.HTTPException, duckdb.IOException), ("404", missing.lower()),
                config, "mismatched-current-payload-denied")
    exact(con, SMALL, SMALL_ROWS, expected_tip)
    report("mismatched-pair", catalog=config["catalog_id"], expected_snapshot=expected_tip,
           actual_snapshot=ids[-1], missing=missing, older_payload_sha256=json_hash(SMALL_ROWS),
           object_sha256=json_hash(inventory(config, listed)))


def run(config):
    action, *args = sys.argv[1:]
    if action == "catalog-fault":
        catalog_fault(config)
        return
    if action == "schemas-missing":
        fail_closed(lambda: connect(config), (duckdb.Error,), ("lake_control.dataset", "does not exist"),
                    config, "catalog-schemas-absent")
        return
    with connect(config) as con:
        con.execute("SET ducklake_max_retry_count = 1")
        if action == "inspect":
            inspect(con, config, *args)
        elif action == "initialize":
            initialize(con)
        elif action == "flush":
            result = con.execute(f"""
                SELECT table_name, rows_flushed FROM ducklake_flush_inlined_data(
                    'lake', schema_name => '{SCHEMA}', table_name => '{INLINE}')
            """).fetchall()
            assert result == [(INLINE, 2)], result
            report("flush", rows=result)
        elif action == "small":
            make_small(con)
        elif action == "compact":
            result = con.execute(f"""
                SELECT table_name, files_processed, files_created FROM ducklake_merge_adjacent_files(
                    'lake', '{SMALL}', schema => '{SCHEMA}', max_compacted_files => 1,
                    max_file_size => {MAX_FILE_BYTES})
            """).fetchall()
            assert result == [(SMALL, 4, 1)], result
            report("compaction", files=result)
        elif action == "expirable":
            make_expirable(con)
        elif action == "expire":
            expire(con)
        elif action == "cleanup":
            cleanup(con, config)
        elif action == "storage-fault":
            storage_fault(con, config)
        elif action == "writer-fault":
            writer_fault(con)
        elif action == "writer-replay":
            writer_replay(con)
        elif action == "backup-objects":
            backup_objects(con, config)
        elif action == "advance":
            con.execute("BEGIN")
            insert(con, SMALL, NEWER_ROW)
            commit(con, "newer")
            exact(con, SMALL, SMALL_ROWS + [NEWER_ROW])
        elif action == "mismatch":
            mismatch(con, config, int(args[0]))
        else:
            raise ValueError(f"Unknown maintenance action {action}")
    verify_limits(observe=True)
    cgroup = Path("/sys/fs/cgroup")
    cpu = dict(line.split() for line in (cgroup / "cpu.stat").read_text().splitlines())
    memory = dict(line.split() for line in (cgroup / "memory.events").read_text().splitlines())
    assert memory["oom"] == memory["oom_kill"] == "0", memory
    report("client-resource", action=action, cpu_usec=int(cpu["usage_usec"]),
           memory_peak_bytes=int((cgroup / "memory.peak").read_text()))
