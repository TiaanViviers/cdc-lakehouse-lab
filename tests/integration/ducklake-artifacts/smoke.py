"""Exercise the staged clients against one disposable catalog."""
import csv
import os
from pathlib import Path
import subprocess
import sys

import duckdb

root = Path.cwd()
catalog_ip, writer_file, reader_file, admin_file = sys.argv[1:]
assert os.geteuid() == os.getegid() == 65534
try:
    with Path(admin_file).open("rb"):
        raise SystemExit("STOP: DuckDB client can open the PostgreSQL bootstrap secret")
except PermissionError:
    print("PASS: PostgreSQL bootstrap secret inaccessible to client UID/GID 65534")
assert sys.version_info[:3] == (3, 12, 3), sys.version
assert duckdb.__version__ == "1.5.6", duckdb.__version__
print("CPython", sys.version.split()[0], "wheel", duckdb.__version__)

settings = {
    "allow_unsigned_extensions": "false",
    "autoload_known_extensions": "false",
    "autoinstall_known_extensions": "false",
    "threads": "1",
    "memory_limit": "128MB",
    "max_temp_directory_size": "0B",
    "enable_external_file_cache": "false",
}
setup = "".join(f"SET {key} = '{value}';\n" for key, value in settings.items())
extension_ids = {"ducklake": "ac7595b0", "httpfs": "4bc690d", "postgres_scanner": "318dabb"}
load = "".join(f"LOAD '{root}/extensions/{name}.duckdb_extension';\n"
               for name in extension_ids)
engine_sql = "SELECT library_version, source_id, (SELECT platform FROM pragma_platform()) FROM pragma_version();"
extension_sql = """
SELECT extension_name, extension_version, loaded, install_mode
FROM duckdb_extensions()
WHERE extension_name IN ('ducklake', 'httpfs', 'postgres_scanner')
ORDER BY extension_name;
"""
expected_engine = [("v1.5.6", "069cc9f9b5", "linux_amd64")]
expected_extensions = [(name, version, "true", "NOT_INSTALLED")
                       for name, version in sorted(extension_ids.items())]


def cli(sql, env=None):
    return subprocess.run([str(root / "duckdb"), "-init", "/dev/null", "-batch", "-bail",
                           "-csv", "-noheader"], input=sql, env=env, text=True,
                          capture_output=True, timeout=25)


def cli_rows(sql, env=None):
    result = cli(setup + load + "SET pg_connection_limit = 2;\n" + sql, env)
    if result.returncode:
        raise SystemExit(result.stderr.strip())
    return [tuple(row) for row in csv.reader(result.stdout.splitlines())]


def identity(label, engine, extensions):
    print(label, "engine", engine, "extensions", extensions)
    assert engine == expected_engine
    assert extensions == expected_extensions


def credentials(role, password_file):
    return dict(os.environ, PGUSER=role, PGPASSWORD=Path(password_file).read_text().strip(),
                PGOPTIONS="-c statement_timeout=5000 -c lock_timeout=3000")


with duckdb.connect(config=settings) as con:
    print("Wheel connection initialized")
    for statement in load.splitlines():
        print(statement.replace(str(root), "<scratch>"))
        con.execute(statement)
    rows = con.execute(extension_sql).fetchall()
    identity("wheel", con.execute(engine_sql).fetchall(),
             [(name, build, str(loaded).lower(), mode) for name, build, loaded, mode in rows])
    con.execute("SET pg_connection_limit = 2")
    os.environ.update(credentials("smoke_writer", writer_file))
    catalog = f"ducklake:postgres:host={catalog_ip} dbname=smoke connect_timeout=3 sslmode=disable"
    con.execute(f"""
        ATTACH '{catalog}' AS lake (METADATA_SCHEMA 'artifact_meta',
            DATA_PATH '{root}/data/', AUTOMATIC_MIGRATION false, DATA_INLINING_ROW_LIMIT 0);
        CREATE TABLE lake.main.payload (id INTEGER, label VARCHAR, amount_cents BIGINT);
        INSERT INTO lake.main.payload VALUES (17, 'artifact-probe', 2600), (23, 'sentinel', -105);
    """)
    files = con.execute("""
        SELECT file_count, file_size_bytes FROM ducklake_table_info('lake')
        WHERE table_name = 'payload'
    """).fetchall()
    snapshots = con.execute("SELECT snapshot_id FROM ducklake_snapshots('lake') ORDER BY 1").fetchall()
    print("payload metadata", files, "snapshots", snapshots)
    assert len(files) == 1 and files[0][0] == 1 and 0 < files[0][1] < 1024 * 1024
    assert snapshots == [(0,), (1,), (2,)]

identity("CLI", cli_rows(engine_sql), cli_rows(extension_sql))
actual = cli_rows(f"""
    ATTACH '{catalog}' AS lake (METADATA_SCHEMA 'artifact_meta',
        READ_ONLY, CREATE_IF_NOT_EXISTS false, AUTOMATIC_MIGRATION false);
    SELECT id, label, amount_cents FROM lake.main.payload ORDER BY id;
""", credentials("smoke_reader", reader_file))
print("independent CLI payload", actual)
assert actual == [("17", "artifact-probe", "2600"), ("23", "sentinel", "-105")]

for name, message in (("wrong", "v1.5.1"), ("tampered", "signature")):
    path = root / name / "ducklake.duckdb_extension"
    result = cli(setup + f"LOAD '{path}';")
    print(name, "control", result.returncode, result.stderr.strip())
    assert result.returncode == 1 and message in result.stderr.lower()
    if name == "wrong":
        assert "v1.5.6" in result.stderr
