"""Read Bronze independently and compare every retained fixture checkpoint."""
from dataclasses import asdict
import json
from pathlib import Path
import sys

from client import connect, verify_limits

sys.path.insert(0, "/lab")
from scripts.bronze.generate import delivery_batches
from scripts.bronze.load import batch_receipt, decode_events, read_events
from scripts.bronze.verify import verify
from tests.fixture_oracle import compare_checkpoint
from tests.unit.test_bronze_fixture import (
    CHECKPOINTS, LEGACY_SCHEDULE, expected_groups, jsonl, sha,
)

DIGESTS = json.loads((Path("/lab/tests/fixtures/bronze_v1/sha256.json")).read_text())


def expected_checkpoint(scenario, batch_name):
    if scenario == "legacy":
        return dict(LEGACY_SCHEDULE)[batch_name]
    if scenario == "s04-rollback" and batch_name.startswith("S05-"):
        return f"S04-rollback-after-{batch_name[-1]}"
    if scenario == "zero-payments":
        return scenario
    return "S05" if batch_name == "S05-B" else batch_name


def verify_view(con, catalog_id, scenario, index, *, current=False):
    batches = list(delivery_batches(scenario))
    groups = list(expected_groups(scenario))
    name, batch = batches[index]
    receipt = batch_receipt(con, batch[0]["generation_id"], name)
    snapshot_id = receipt["snapshot_id"]
    version = None if current else snapshot_id
    stream, generation = batch[0]["stream_id"], batch[0]["generation_id"]
    physical = [record for _, records in batches[:index + 1] for record in records]

    expected_receipt = {
        "catalog_id": catalog_id, "snapshot_id": snapshot_id, "contract_version": 1,
        "scenario": scenario, "stream_id": stream, "generation_id": generation,
        "batch_id": name, "first_delivery_seq": batch[0]["delivery_seq"],
        "last_delivery_seq": batch[-1]["delivery_seq"], "delivery_count": len(batch),
        "delivery_sha256": sha(batch),
        "event_sha256": sha({k: v for k, v in record.items() if k != "delivery_seq"}
                            for record in batch),
    }
    assert receipt == expected_receipt, (receipt, expected_receipt)
    rows = read_events(con, stream, generation, version)
    records = decode_events(rows)
    assert jsonl(records) == jsonl(physical), (scenario, name, snapshot_id)
    assert [row[2] for row in rows] == [
        batch_id for batch_id, deliveries in batches[:index + 1] for _ in deliveries
    ]

    result = verify(records, scenario=scenario, catalog_id=catalog_id, snapshot_id=snapshot_id)
    sequence = (0, 1, 2, 3, 3, 3, 3, 5, 6, 6)[index] if scenario == "legacy" else index
    logical = [record for _, group in groups[:sequence + 1] for record in group]
    assert jsonl(result.ordered_records) == jsonl(logical)
    assert result.cut.transaction_seq == sequence
    assert result.cut.prefix_sha256 == sha(logical)
    assert result.unique_record_count == len({record["event_id"] for record in physical})
    checkpoint = expected_checkpoint(scenario, name)
    actual = {
        table: [{key: value.replace(".000000Z", "Z") if key.endswith("_at") else value
                 for key, value in row.items()} for row in values]
        for table, values in result.checkpoint.items()
    }
    assert not (differences := compare_checkpoint(CHECKPOINTS[checkpoint], actual)), differences
    if scenario == "legacy" and 4 <= index <= 6:
        assert result.held_reason == "transaction 4 missing rows", result.held_reason
    wire_sha = sha(records)
    if index == len(batches) - 1:
        assert wire_sha == DIGESTS[scenario]["deliveries"]
        assert result.cut.prefix_sha256 == DIGESTS[scenario]["final_prefix"]
    print("Cut", json.dumps({
        **asdict(result.cut), "mode": "current" if current else "retained", "batch_id": name,
        "checkpoint": checkpoint, "deliveries": len(records), "unique": result.unique_record_count,
        "wire_sha256": wire_sha, "report": actual["report"], "reason": result.held_reason,
    }, sort_keys=True))


def run(config):
    scenario, start, stop, *flags = sys.argv[1:]
    with connect(config) as con:
        for index in range(int(start), int(stop)):
            verify_view(con, config["catalog_id"], scenario, index)
        if flags == ["current"]:
            verify_view(con, config["catalog_id"], scenario, int(stop) - 1, current=True)
        verify_limits(observe=True)
