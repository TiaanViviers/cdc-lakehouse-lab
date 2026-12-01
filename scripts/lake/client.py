"""Offline DuckLake setup and guarded attachment for Python and the CLI."""
import json
import os
from pathlib import Path
import re
import resource
import runpy
import subprocess
import sys

from credentials import LAKE
from probe import private_ports, request

DATA_ROOT = f"s3://{LAKE}/"
MARKER = "_cdc_lab/catalog-id"
PG_DSN = "host=lake-catalog dbname=lake_catalog connect_timeout=3 sslmode=disable"
BUILDS = {"ducklake": "ac7595b0", "httpfs": "4bc690d", "postgres_scanner": "318dabb"}
SETTINGS = {
    "allow_unsigned_extensions": "false",
    "autoinstall_known_extensions": "false",
    "autoload_known_extensions": "false",
    "threads": "1",
    "memory_limit": "128MB",
    "max_temp_directory_size": "0B",
    "enable_external_file_cache": "false",
}
HTTP_SETTINGS = {
    "http_timeout": "5",
    "http_retries": "0",
    "s3_uploader_thread_limit": "1",
}


def quoted(value):
    return "'" + value.replace("'", "''") + "'"


def valid_id(value):
    if not re.fullmatch(r"[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}", value):
        raise ValueError("Invalid expected catalog identity")
    return value


def sql_guard(condition, message):
    return f"SET VARIABLE lake_check = (SELECT CASE WHEN ({condition}) THEN true ELSE error('{message}') END);"


def before_attach(config):
    settings = [f"SET {key} = {quoted(value)};" for key, value in SETTINGS.items()]
    loads = [f"LOAD '/stage/extensions/{name}.duckdb_extension';" for name in BUILDS]
    http_settings = [f"SET {key} = {quoted(value)};" for key, value in HTTP_SETTINGS.items()]
    builds = ", ".join(f"('{name}', '{build}')" for name, build in BUILDS.items())
    s3 = config["s3"]
    return "\n".join([*settings, *loads, *http_settings, "SET pg_connection_limit = 2;",
        sql_guard("""(SELECT library_version = 'v1.5.6' AND source_id = '069cc9f9b5'
                      FROM pragma_version()) AND (SELECT platform = 'linux_amd64' FROM pragma_platform())""",
                  "Unexpected DuckDB engine"),
        sql_guard(f"""(SELECT count(*) FROM duckdb_extensions()
                     WHERE (extension_name, extension_version) IN ({builds})
                       AND loaded AND install_mode = 'NOT_INSTALLED') = 3""",
                  "Unexpected staged extensions"),
        f"""CREATE SECRET lake_objects (
                TYPE s3, PROVIDER config, KEY_ID {quoted(s3['accessKey'])},
                SECRET {quoted(s3['secretKey'])}, REGION 'us-east-1', ENDPOINT 'object-store:8333',
                URL_STYLE 'path', USE_SSL false, SCOPE '{DATA_ROOT}'
            );""",
    ])


def guard(config, *, create=False):
    expected = valid_id(config["catalog_id"])
    root = quoted(config["data_root"])
    pg_query = ("SELECT catalog_id::text, data_root, ready, "
                "to_regclass('lake_meta.ducklake_metadata') IS NOT NULL AS initialized "
                "FROM lake_control.dataset")
    ready = "NOT ready" if create else "ready AND initialized"
    return "\n".join([
        f"ATTACH '{PG_DSN}' AS lake_identity (TYPE postgres, READ_ONLY, SCHEMA 'lake_control');",
        f"CREATE TEMP VIEW lake_dataset AS SELECT * FROM postgres_query('lake_identity', {quoted(pg_query)});",
        sql_guard(f"""(SELECT count(*) = 1 AND bool_and(catalog_id = '{expected}' AND {ready})
                        FROM lake_dataset)""", "Catalog identity or readiness mismatch"),
        sql_guard(f"(SELECT data_root = {root} FROM lake_dataset)", "Catalog data root mismatch"),
        "DROP VIEW lake_dataset;",
        "DETACH lake_identity;",
        sql_guard(f"""(SELECT content FROM read_text('{DATA_ROOT}{MARKER}')) = '{expected}'""",
                  "Object store catalog identity mismatch"),
    ])


def attach(config, *, create=False):
    read_only = ", READ_ONLY" if config["role"] == "reader" else ""
    return f"""ATTACH 'ducklake:postgres:{PG_DSN}' AS lake (
        METADATA_SCHEMA 'lake_meta', DATA_PATH {quoted(config['data_root'])},
        CREATE_IF_NOT_EXISTS {str(create).lower()}, AUTOMATIC_MIGRATION false,
        OVERRIDE_DATA_PATH false, DATA_INLINING_ROW_LIMIT 0{read_only});"""


def metadata_guard(config):
    query = ("SELECT key, value FROM lake_meta.ducklake_metadata "
             "WHERE scope IS NULL AND key IN ('version', 'data_path')")
    return "\n".join([
        f"ATTACH '{PG_DSN}' AS lake_identity (TYPE postgres, READ_ONLY, SCHEMA 'lake_control');",
        sql_guard(f"""(SELECT count(*) = 2 AND
                          count(*) FILTER (WHERE key = 'version' AND value = '1.0') = 1 AND
                          count(*) FILTER (WHERE key = 'data_path' AND value = {quoted(config['data_root'])}) = 1
                       FROM postgres_query('lake_identity', {quoted(query)}))""",
                  "DuckLake format or data root mismatch"),
        "DETACH lake_identity;",
    ])


def prelude(config, *, create=False):
    os.environ.update(PGUSER="lake_" + config["role"], PGPASSWORD=config["password"])
    parts = [before_attach(config), guard(config, create=create)]
    if create:
        parts.extend([attach(config, create=True), metadata_guard(config)])
    else:
        parts.extend([metadata_guard(config), attach(config)])
    return "\n".join(parts) + "\n"


def connect(config):
    """Return a new in-memory connection with the verified lake attached as lake."""
    import duckdb

    if duckdb.__version__ != "1.5.6":
        raise RuntimeError("Unexpected DuckDB wheel")
    con = duckdb.connect(config=SETTINGS)
    try:
        con.execute(prelude(config))
    except BaseException:
        con.close()
        raise
    return con


def object_setup(config):
    from credentials import SIBLING
    from probe import CONTROL, CONTROL_KEY, put

    private_ports()
    admin = config["bootstrap"]
    for bucket in (LAKE, SIBLING):
        request(f"create {bucket}", admin, "PUT", bucket)
    put("seed sibling control", admin, SIBLING, CONTROL_KEY, CONTROL)
    put("bind object namespace", config["s3"], LAKE, MARKER, valid_id(config["catalog_id"]).encode())


def redact(text, config):
    private = [config["password"], *config["s3"].values()]
    private.extend(config.get("bootstrap", {}).values())
    for secret in private:
        if secret:
            text = text.replace(secret, "<redacted>")
    return text


def verify_limits(*, observe=False):
    expected = {"memory.max": "402653184", "memory.swap.max": "0",
                "cpu.max": "37000 100000", "pids.max": "64"}
    cgroup = Path("/sys/fs/cgroup")
    actual = {name: (cgroup / name).read_text().strip() for name in expected}
    if actual != expected or resource.getrlimit(resource.RLIMIT_NOFILE) != (128, 128):
        raise RuntimeError(f"Unexpected client limits: {actual}")
    if observe:
        peaks = {name: (cgroup / name).read_text().strip() for name in ("memory.peak", "pids.peak")}
        print(f"Client cgroup {actual} peaks {peaks}")


def main(config, mode, *args):
    verify_limits()
    if mode == "s3-init":
        object_setup(config)
    elif mode == "s3-retired":
        from credentials import SIBLING
        from probe import CONTROL_KEY

        request("retired bucket bootstrap", config["bootstrap"], "GET", SIBLING, CONTROL_KEY,
                status=403, code="InvalidAccessKeyId")
        body, _ = request("signed object identity read", config["s3"], "GET", LAKE, MARKER)
        if body != config["catalog_id"].encode():
            raise RuntimeError("Incorrect object identity bytes")
    elif mode == "bootstrap":
        import duckdb

        with duckdb.connect(config=SETTINGS) as con:
            con.execute(prelude(config, create=True))
    elif mode == "cli":
        result = subprocess.run(
            ["/stage/duckdb", "-init", "/dev/null", "-batch", "-bail", "-csv", "-noheader"],
            input=".output /dev/null\n" + prelude(config) + ".output stdout\n" + config["sql"],
            text=True, check=False,
            stdout=subprocess.PIPE, stderr=subprocess.PIPE,
        )
        sys.stdout.write(redact(result.stdout, config))
        sys.stderr.write(redact(result.stderr, config))
        return result.returncode
    elif mode == "python":
        # The scenario is trusted code staged by the guest operator.
        sys.argv = list(args)
        runpy.run_path(args[0])["run"](config)
    else:
        raise ValueError("Unknown catalog client mode")
    return 0


if __name__ == "__main__":
    configuration = json.load(sys.stdin)
    try:
        raise SystemExit(main(configuration, *sys.argv[1:]))
    except Exception as exc:
        # Libraries can embed credentials in diagnostics. Never emit tracebacks
        # or an exception payload before filtering the current role's secrets.
        message = redact(str(exc), configuration)
        print(f"{type(exc).__name__}: {message}", file=sys.stderr)
        raise SystemExit(1)
