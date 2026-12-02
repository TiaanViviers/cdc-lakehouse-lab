"""Test only the staged interpreter, wheel and signed local extensions."""

from pathlib import Path
import runpy
import shutil
import sys

import duckdb

SETTINGS = {
    "allow_unsigned_extensions": "false",
    "autoload_known_extensions": "false",
    "autoinstall_known_extensions": "false",
    "threads": "1",
    "memory_limit": "128MB",
    "max_temp_directory_size": "0B",
}
EXTENSIONS = {"ducklake": "ac7595b0", "postgres_scanner": "318dabb", "httpfs": "4bc690d"}


def load(connection, path):
    literal = str(path).replace("'", "''")
    connection.execute(f"LOAD '{literal}'")


def main(scratch):
    result = runpy.run_path(str(Path(__file__).with_name("probe.py")))["payload"]()
    assert result["total"] == 42 and result["python_version"] == "3.12.16"
    assert result["python_sha256"] == "e74c565bbccaaf3c2ec6527962890418ab6fe740c19129b02ae1b7effc322230"
    print("Host probe", {key: result[key] for key in ("total", "python_version", "python_sha256")})
    with duckdb.connect(":memory:", config=SETTINGS) as connection:
        for extension in ("postgres_scanner", "httpfs", "ducklake"):
            load(connection, scratch / f"{extension}.duckdb_extension")
        engine = connection.execute("PRAGMA version").fetchone()[:2]
        assert engine == ("v1.5.6", "069cc9f9b5"), engine
        builds = dict(connection.execute("""
            SELECT extension_name, extension_version FROM duckdb_extensions()
            WHERE loaded AND extension_name IN ('ducklake', 'postgres_scanner', 'httpfs')
        """).fetchall())
        assert builds == EXTENSIONS, builds
        rows = connection.execute("SELECT sum(x) FROM (VALUES (4), (11), (27)) AS t(x)").fetchall()
        assert rows == [(42,)], rows
        print("Local signed builds", engine, builds, "rows", rows)
    tampered = scratch / "tampered.duckdb_extension"
    shutil.copyfile(scratch / "ducklake.duckdb_extension", tampered)
    with tampered.open("r+b") as stream:
        first = stream.read(1)
        stream.seek(0)
        stream.write(bytes([first[0] ^ 1]))
    for name, diagnostic in (("wrong-ducklake", "v1.5.1"), ("tampered", "signature")):
        with duckdb.connect(":memory:", config=SETTINGS) as connection:
            try:
                load(connection, scratch / f"{name}.duckdb_extension")
            except duckdb.Error as error:
                assert diagnostic in str(error).lower(), str(error)
                print(f"{name} control: rejected ({diagnostic})")
            else:
                raise SystemExit(f"{name} control unexpectedly loaded")


if __name__ == "__main__":
    main(Path(sys.argv[1]))
