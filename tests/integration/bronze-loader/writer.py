"""Use the designated guarded writer to load the reviewed Bronze fixture."""
import json
import sys

from client import connect, verify_limits

sys.path.insert(0, "/lab")
from scripts.bronze.contract import ContractError
from scripts.bronze.generate import delivery_batches
from scripts.bronze.load import append_batch, initialize


def append(con, catalog_id, scenario, name, records):
    return append_batch(con, catalog_id=catalog_id, scenario=scenario,
                        batch_id=name, deliveries=records)


def rejected(con, catalog_id, name, records, message):
    try:
        append(con, catalog_id, "legacy", name, records)
    except ContractError as exc:
        assert message in str(exc), exc
        print(f"Rejected {name}: {message}")
    else:
        raise AssertionError(f"accepted invalid batch {name}")


def run(config):
    mode, scenario, start, stop, *flags = sys.argv[1:]
    catalog_id = config["catalog_id"]
    batches = list(delivery_batches(scenario))[int(start):int(stop)]
    with connect(config) as con:
        if mode == "load":
            initialize(con)
        for name, records in batches:
            receipt = append(con, catalog_id, scenario, name, records)
            if flags == ["drop-ack"]:
                assert len(batches) == 1
                print("Simulated writer exit after commit and before receipt delivery")
                raise SystemExit(75)
            print("Batch", json.dumps(receipt, sort_keys=True))
        if mode == "retry":
            assert scenario == "legacy" and len(batches) == 1
            name, records = batches[0]
            current = con.execute("FROM lake.current_snapshot()").fetchone()[0]
            assert receipt["snapshot_id"] == current
            assert con.execute("FROM lake.last_committed_snapshot()").fetchone() == (None,)
            reordered = [dict(record, delivery_seq=27 + i) for i, record in enumerate(records)]
            conflicting = dict(reordered[-1], payload_sha256="0" * 64)
            rejected(con, catalog_id, name, reordered, "disagrees with retry")
            rejected(con, catalog_id, "conflicting-marker", [conflicting], "conflicting delivery")
            rejected(con, catalog_id, "physical-gap",
                     [dict(records[0], delivery_seq=28)], "physical append order")
            assert con.execute("FROM lake.current_snapshot()").fetchone() == (current,)
            print(f"Exact lost-ack retry and rejected appends left snapshot {current} unchanged")
        verify_limits(observe=True)
