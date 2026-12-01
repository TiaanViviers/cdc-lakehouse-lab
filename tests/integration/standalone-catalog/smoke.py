"""Verify the file-backed sentinel, privilege denials and matching S3 namespace."""
from hashlib import sha256
import sys

from client import DATA_ROOT, LAKE, MARKER, PG_DSN, connect, verify_limits
from probe import CONTROL_KEY, SIBLING, private_ports, put, request, xml

ROWS = [(17, "catalog-smoke", 2600), (23, "sentinel", -105)]


def run(config):
    assert sys.version_info[:3] == (3, 12, 12)
    if sys.argv[1] in {"mismatch-object", "restore-object"}:
        payload = b"00000000-0000-0000-0000-000000000000"
        if sys.argv[1] == "restore-object":
            payload = config["catalog_id"].encode()
        put("test object identity", config["s3"], LAKE, MARKER, payload)
        return
    with connect(config) as con:
        if sys.argv[1] == "seed":
            con.execute("""
                BEGIN;
                CREATE SCHEMA lake.catalog_probe;
                CREATE TABLE lake.catalog_probe.payload (id INTEGER, label VARCHAR, cents BIGINT);
                INSERT INTO lake.catalog_probe.payload VALUES
                    (17, 'catalog-smoke', 2600), (23, 'sentinel', -105);
                COMMIT;
            """)
            return

        rows = con.execute("SELECT * FROM lake.catalog_probe.payload ORDER BY id").fetchall()
        assert rows == ROWS, rows
        versions = con.execute("SELECT snapshot_id FROM ducklake_snapshots('lake') ORDER BY 1").fetchall()
        assert versions == [(0,), (1,)], versions
        historical = con.execute(
            "SELECT * FROM lake.catalog_probe.payload AT (VERSION => 1) ORDER BY id"
        ).fetchall()
        assert historical == ROWS, historical
        [(path, size)] = con.execute("""
            SELECT data_file, data_file_size_bytes
            FROM ducklake_list_files('lake', 'payload', schema => 'catalog_probe')
        """).fetchall()
        assert path.startswith(DATA_ROOT) and 0 < size < 1024 * 1024, (path, size)
        key = path.removeprefix(DATA_ROOT)
        reader = config["s3"]
        data, _ = request("read referenced Parquet", reader, "GET", LAKE, key)
        assert len(data) == size and data[:4] == data[-4:] == b"PAR1"
        ranged, headers = request("range on referenced Parquet", reader, "GET", LAKE, key,
                                  status=206, headers={"range": "bytes=0-3"})
        assert ranged == b"PAR1" and headers["Content-Range"] == f"bytes 0-3/{size}"
        listing, _ = request("list lake", reader, "GET", LAKE,
                             query={"list-type": "2", "max-keys": "10"})
        items = xml(listing)
        assert items.findtext("IsTruncated") == "false"
        assert sorted(item.text for item in items.findall("Contents/Key")) == sorted([MARKER, key])
        print(f"Cold Python rows={rows} snapshots={versions} bytes={size} sha256={sha256(data).hexdigest()}")

        request("reader overwrite", reader, "PUT", LAKE, key, status=403, code="AccessDenied")
        request("reader delete", reader, "DELETE", LAKE, key, status=403, code="AccessDenied")
        request("sibling bucket", reader, "GET", SIBLING, CONTROL_KEY, status=403, code="AccessDenied")
        private_ports()
        try:
            con.execute("DELETE FROM lake.catalog_probe.payload WHERE false")
        except Exception as exc:
            assert "read-only" in str(exc).lower(), exc
        else:
            raise AssertionError("Read-only DuckLake mutation accepted")
        con.execute(f"ATTACH '{PG_DSN}' AS pg_rights (TYPE postgres, SCHEMA 'lake_meta')")
        for query in (
            "DELETE FROM lake_meta.ducklake_snapshot WHERE false",
            "CREATE TABLE lake_meta.reader_denied (id int)",
            "UPDATE lake_control.dataset SET ready = false WHERE false",
        ):
            try:
                con.execute("CALL postgres_execute('pg_rights', ?)", [query])
            except Exception as exc:
                assert "permission denied" in str(exc).lower(), exc
            else:
                raise AssertionError(f"Reader SQL mutation accepted: {query}")
        print("Reader PostgreSQL metadata DML, schema DDL and control writes denied")
        verify_limits(observe=True)
