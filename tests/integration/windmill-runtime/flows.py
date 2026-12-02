"""Submit and reconcile the bounded Flow cases from the server's network namespace."""

import json
from datetime import datetime, timedelta, timezone
from pathlib import Path
import re
import sys
from time import monotonic, sleep
from urllib.error import HTTPError
from uuid import UUID

from api import request_bytes

WORKSPACE = "lab_runtime"
PREFIX = f"/w/{WORKSPACE}"
FLOW = "f/runtime/offline_probe"
SCHEDULE = "f/runtime/offline_tick"
EXPECTED_LIMITS = {
    "cpu.max": "200000 100000",
    "memory.max": "1610612736",
    "memory.swap.max": "0",
    "pids.max": "128",
}
PYTHON_SHA = "e74c565bbccaaf3c2ec6527962890418ab6fe740c19129b02ae1b7effc322230"


def expect(test, label):
    if not test:
        raise SystemExit(f"STOP: {label}")


def wait_for(check, seconds, label):
    deadline = monotonic() + seconds
    while monotonic() < deadline:
        result = check()
        if result:
            return result
        sleep(0.5)
    raise SystemExit(f"STOP: {label} deadline ({seconds}s)")


class Run:
    def __init__(self, token):
        self.token = token

    def request(self, method, path, data=None, *, allow_missing=False):
        try:
            return request_bytes(
                self.token, method, path, json.dumps(data).encode() if data is not None else None,
                diagnostic=True,
            )
        except HTTPError as error:
            if allow_missing and error.code == 404:
                return None
            diagnostic = error.read(1024).decode(errors="replace")
            raise SystemExit(f"{method} {path}: HTTP {error.code} {json.dumps(diagnostic)}") from None

    def get(self, path, *, allow_missing=False):
        payload = self.request("GET", path, allow_missing=allow_missing)
        return json.loads(payload) if payload is not None else None

    def completed(self, job_id):
        UUID(job_id)
        return self.get(f"{PREFIX}/jobs_u/completed/get/{job_id}", allow_missing=True)

    def mark_phase(self, trace_marker, work, phase):
        marker = work / "dns-phase.new"
        marker.write_text(phase + "\n")
        marker.replace(work / "dns-phase")
        trace_marker.write_text(f"EXP034:{phase}\n")

    def submit(self, root, out, worker_context, trace_marker):
        self.request("POST", "/workspaces/create", {"id": WORKSPACE, "name": "Lab runtime"})
        expect("lab-runtime" in self.get(f"{PREFIX}/workers/custom_tags")
               and "lab-runtime" not in self.get("/w/admins/workers/custom_tags"),
               "assignable worker tag is missing or available outside the lab workspace")
        print("Assignable lab-runtime tag verified in lab_runtime and absent from admins", flush=True)
        self.request("POST", f"{PREFIX}/folders/create", {"name": "runtime", "extra_perms": {"g/all": False}})
        flow = json.loads((root / "flow.json").read_text())
        flow["value"]["modules"][0]["value"]["content"] = (root / "probe.py").read_text()
        self.mark_phase(trace_marker, out.parent, "deployment")
        self.request("POST", f"{PREFIX}/flows/create", flow)
        deploy = self.get(f"{PREFIX}/flows/deployment_status/p/{FLOW}")
        dependency = wait_for(lambda: self.completed(deploy["job_id"]), 30, "deployment dependency")
        logs = self.get(f"{PREFIX}/jobs_u/get_completed_logs_tail/{dependency['id']}")
        expect(isinstance(logs, str) and 0 < len(logs) <= 20000, "dependency log absent or oversized")
        # The fixture is synthetic. The guest redactor still filters this bounded excerpt.
        print("Deployment dependency log", json.dumps(logs[:4000]), flush=True)
        expect(dependency["success"] and dependency["tag"] == "dependency"
               and dependency["job_kind"] == "flowdependencies" and not deploy["lock_error_logs"],
               "deployment dependency failed or was routed incorrectly")
        print("Deployment dependency", json.dumps(identity(dependency, timed=True)), flush=True)

        self.mark_phase(trace_marker, out.parent, "manual")
        reply = self.request("POST", f"{PREFIX}/jobs/run/f/{FLOW}", {})
        manual_id = str(UUID(reply.decode().strip().strip('"')))
        print("Manual enqueue acknowledged", manual_id, datetime.now(timezone.utc).isoformat(), flush=True)
        manual = self.prove(manual_id, None, worker_context, 20)
        self.mark_phase(trace_marker, out.parent, "scheduled")
        target_tick = datetime.now(timezone.utc).replace(microsecond=0) + timedelta(seconds=18)
        self.request("POST", f"{PREFIX}/schedules/create", {
            "path": SCHEDULE, "schedule": f"{target_tick.second} * * * * *", "timezone": "UTC",
            "script_path": FLOW, "is_flow": True, "enabled": True, "args": {},
            "tag": "lab-runtime", "no_flow_overlap": True, "cron_version": "v2",
            "permissioned_as": "g/all", "preserve_permissioned_as": True,
        })
        try:
            def tick():
                jobs = self.get(f"{PREFIX}/jobs/list?schedule_path={SCHEDULE}&per_page=5")
                matches = [job for job in jobs if job.get("schedule_path") == SCHEDULE
                           and job.get("script_path") == FLOW and not job.get("is_flow_step")]
                expect(len(matches) <= 1, "more than one scheduled candidate")
                return matches[0] if matches else None

            queued = wait_for(tick, 15, "schedule queue insertion")
            tick_id = queued["id"]
            expect(tick_id != manual_id and queued.get("running") is False
                   and datetime.fromisoformat(queued["scheduled_for"]) == target_tick,
                   "scheduled queue ID, state or cron time mismatch")
            print("Scheduled queue", json.dumps(identity(queued)), flush=True)
            scheduled = self.prove(tick_id, SCHEDULE, worker_context, 50)
            expect(datetime.fromisoformat(scheduled[0]["started_at"]) >= target_tick,
                   "scheduled Flow started before its cron tick")
        finally:
            self.request("POST", f"{PREFIX}/schedules/setenabled/{SCHEDULE}", {"enabled": False})
        out.write_text(json.dumps([identity(dependency, include_result=True)] + manual + scheduled))

    def prove(self, job_id, schedule, worker_context, seconds):
        parent = wait_for(lambda: self.completed(job_id), seconds, "Flow completion")
        expect(parent["success"] and parent["tag"] == "lab-runtime"
               and parent.get("schedule_path") == schedule, "parent result, tag or trigger mismatch")
        module, = parent["flow_status"]["modules"]
        expect(module["type"] == "Success", "Flow step did not succeed")
        child = wait_for(lambda: self.completed(module["job"]), 4, "completed step record")
        expect(child["success"] and child["parent_job"] == job_id and child["tag"] == "lab-runtime",
               "child status, parent link or tag mismatch")
        result = child["result"]
        expect(
            result == parent["result"]
            and result["total"] == 42 and result["python_version"] == "3.12.16"
            and result["python_sha256"] == PYTHON_SHA and result["pid"] > 0
            and re.fullmatch(r"pid:\[\d+\]", result["pid_namespace"])
            and result["pid_namespace"] != worker_context["pid_namespace"]
            and result["user_namespace"] != worker_context["user_namespace"]
            and result["net_namespace"] == worker_context["net_namespace"]
            and len(result["process_namespace_pids"]) == 2
            and result["process_namespace_pids"][-1] == result["pid"]
            and result["no_new_privileges"] == 1 and result["seccomp"] == 2
            and result["nofile"] == [512, 512]
            and result["cgroup_inode"] == worker_context["cgroup_inode"]
            and result["cgroup"] == EXPECTED_LIMITS,
            "exact payload or step isolation/resource mismatch",
        )
        records = [identity(job, include_result=True) for job in (parent, child)]
        print("Completed Flow", json.dumps(records), flush=True)
        return records

    def reconcile(self, saved):
        for record in json.loads(saved.read_text()):
            actual = self.completed(record["id"])
            expect(actual and identity(actual, include_result=True) == record, "original job record changed")
        print("Original dependency and both parent/step records retained after replacement", flush=True)


def identity(job, *, include_result=False, timed=False):
    keys = ("id", "tag", "job_kind", "scheduled_for", "created_at", "started_at", "completed_at",
            "duration_ms", "worker", "parent_job", "schedule_path", "success")
    if include_result or timed:
        stamps = [datetime.fromisoformat(job[key]) for key in ("created_at", "started_at", "completed_at")]
        expect(stamps == sorted(stamps), "non-monotonic job timestamps")
    if include_result:
        keys += ("result",)
    return {key: job[key] for key in keys if key in job}


def main():
    token_file, mode, evidence, *arguments = sys.argv[1:]
    run = Run(Path(token_file).read_text().strip())
    if mode == "submit":
        worker, marker = map(Path, arguments)
        run.submit(Path(__file__).parent, Path(evidence), json.loads(worker.read_text()), marker)
    elif mode == "reconcile":
        run.reconcile(Path(evidence))
    else:
        raise SystemExit("invalid Flow mode")


if __name__ == "__main__":
    main()
