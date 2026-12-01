"""Trace DuckLake-generated Bronze data into S3 with separate catalog and S3 controls."""
from hashlib import sha256
import sys

from client import DATA_ROOT, LAKE, MARKER, PG_DSN, connect, verify_limits
from probe import request, xml

sys.path.insert(0, "/lab")
from scripts.bronze.generate import delivery_batches
from scripts.bronze.load import COLUMNS, TABLE, batch_receipt, event_row, snapshot_clause

BATCHES = dict(delivery_batches("legacy"))
GENERATION = BATCHES["S00"][0]["generation_id"]
MAX_FILES = len(BATCHES)
MAX_FILE_BYTES = 1024 * 1024


def files(con, snapshot_id):
    rows = con.execute("""
        SELECT data_file, data_file_size_bytes, delete_file
        FROM ducklake_list_files('lake', 'events', schema => 'bronze', snapshot_version => ?)
        ORDER BY data_file
        LIMIT ?
    """, [snapshot_id, MAX_FILES + 1]).fetchall()
    assert 0 < len(rows) <= MAX_FILES, rows
    result = {}
    for path, size, delete in rows:
        assert path.startswith(DATA_ROOT) and path.endswith(".parquet"), path
        assert delete is None and 8 <= size <= MAX_FILE_BYTES, (path, size, delete)
        assert path not in result, path
        result[path] = size
    return result


def listings(con):
    def snapshot(name):
        return batch_receipt(con, GENERATION, name)["snapshot_id"]

    old, new = snapshot("S05-A-ahead-of-gap"), snapshot("S06-replay")
    previous_old, previous_new = snapshot("S04-early-marker"), snapshot("S05-B")
    old_files, new_files = files(con, old), files(con, new)
    assert len(old_files) == 6 and len(new_files) == MAX_FILES
    assert old_files.items() < new_files.items()
    [old_path] = old_files.keys() - files(con, previous_old).keys()
    [new_path] = new_files.keys() - files(con, previous_new).keys()
    return new_files, (old, old_path), (new, new_path)


def report_objects(con, config, inventory, selected):
    reader = config["role"] == "reader"
    credential = config["s3"]
    if reader:
        data, _ = request("signed Bronze bucket listing", credential, "GET", LAKE,
                          query={"list-type": "2", "max-keys": str(MAX_FILES + 2)})
        listing = xml(data)
        assert listing.findtext("IsTruncated") == "false"
        assert {item.findtext("Key"): int(item.findtext("Size"))
                for item in listing.findall("Contents")} == {
            MARKER: len(config["catalog_id"]), **{
                path.removeprefix(DATA_ROOT): size for path, size in inventory.items()
            }
        }

    for name, (snapshot_id, path) in zip(("S05-A-ahead-of-gap", "S06-replay"), selected):
        key = path.removeprefix(DATA_ROOT)
        size = inventory[path]
        full, _ = request(f"signed GET {name}", credential, "GET", LAKE, key)
        assert len(full) == size and full[:4] == full[-4:] == b"PAR1"
        checksum = sha256(full).hexdigest()
        if reader:
            recovered = bytearray()
            for first, last in ((0, size // 2 - 1), (size // 2, size - 1)):
                ranged, headers = request(f"signed range {name} {first}-{last}", credential,
                                          "GET", LAKE, key, status=206,
                                          headers={"range": f"bytes={first}-{last}"})
                assert headers["Content-Range"] == f"bytes {first}-{last}/{size}"
                assert len(ranged) == last - first + 1
                recovered.extend(ranged)
            assert sha256(recovered).hexdigest() == checksum
            rows = con.execute(f"SELECT {COLUMNS} FROM read_parquet(?) ORDER BY delivery_seq",
                               [path]).fetchall()
            assert rows == [event_row(name, record) for record in BATCHES[name]], rows
        print(f"Object digest {snapshot_id} {path} {size} {checksum}")


def deny_objects(con, selected, catalog_id):
    con.execute("DROP SECRET lake_objects")
    con.execute(f"""
        CREATE SECRET lake_denied (
            TYPE s3, PROVIDER config, KEY_ID 'unprovisioned-bronze-control',
            SECRET 'invalid-local-test-key', REGION 'us-east-1', ENDPOINT 'object-store:8333',
            URL_STYLE 'path', USE_SSL false, SCOPE '{DATA_ROOT}'
        )
    """)

    def catalog_is_readable():
        con.execute(f"ATTACH '{PG_DSN}' AS bronze_control (TYPE postgres, READ_ONLY)")
        row = con.execute("""
            SELECT * FROM postgres_query('bronze_control', 'SELECT catalog_id::text, ready
                FROM lake_control.dataset')
        """).fetchone()
        assert row == (catalog_id, True), row
        con.execute("DETACH bronze_control")
        assert listings(con)[1:] == selected

    catalog_is_readable()
    bad = {"accessKey": "unprovisioned-bronze-control", "secretKey": "invalid-local-test-key"}
    for index, (snapshot_id, path) in enumerate(selected):
        request("signed Bronze object denial", bad, "GET", LAKE, path.removeprefix(DATA_ROOT),
                status=403, code="InvalidAccessKeyId")
        version = snapshot_id if index == 0 else None
        try:
            con.execute(f"""
                SELECT delivery_jsonl FROM {TABLE} {snapshot_clause(version)}
                WHERE generation_id = ? AND delivery_seq = ?
            """, [GENERATION, (18, 26)[index]]).fetchall()
        except Exception as exc:
            message = str(exc).lower()
            assert "403" in message and path.split("/")[2] in message, exc
        else:
            raise AssertionError(f"file-backed query remained readable at {snapshot_id}")
        print(f"{'Retained' if index == 0 else 'Current'} Bronze payload read failed with HTTP 403")
    catalog_is_readable()
    print("PostgreSQL catalog identity, retained receipts and file references readable before and after S3 denial")


def run(config):
    with connect(config) as con:
        inventory, *selected = listings(con)
        selected = tuple(selected)
        if sys.argv[1] == "deny":
            deny_objects(con, selected, config["catalog_id"])
        else:
            report_objects(con, config, inventory, selected)
        verify_limits(observe=True)
