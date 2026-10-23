"""Actual scoped HTTP/native-MCP/Temporal acceptance; credentials never enter reports."""

from datetime import datetime, timezone
from concurrent.futures import ThreadPoolExecutor
import json
import os
from pathlib import Path
import time
from urllib.error import HTTPError
from urllib.request import Request, urlopen
from uuid import uuid4

ROOT = Path(__file__).resolve().parents[1]
chapter = json.loads((ROOT / "chapter.json").read_text())
base = f"http://127.0.0.1:{chapter['port']}/api"


def api(path, body=None, token=None):
    headers = {"Content-Type": "application/json"}
    if token:
        headers["Authorization"] = "Bearer " + token
    with urlopen(Request(base + path, headers=headers,
                         data=json.dumps(body).encode() if body is not None else None),
                 timeout=30) as response:
        return json.load(response)


def denied(path, status, body=None, token=None):
    try:
        api(path, body, token)
    except HTTPError as exc:
        assert exc.code == status, (exc.code, exc.read())
        return json.load(exc)
    raise AssertionError("Expected explicit HTTP rejection")


def wait_job(key):
    deadline = time.monotonic() + 90
    while time.monotonic() < deadline:
        value = api("/jobs/"+key)
        if value["status"] not in ("pending", "running"):
            return value
        time.sleep(0.2)
    raise AssertionError("Job did not reach a terminal state")


checks, artifacts = [], {}
number = chapter["number"]
if number == 19:
    tokens = {name: os.environ[name+"_TOKEN"] for name in (
        "LEARNER_BLUE", "PEER_BLUE", "LEARNER_GREEN", "INSTRUCTOR_BLUE", "SERVICE_BLUE")}
    denied("/identity", 401)
    denied("/identity", 403, token="unissued")
    blue = api("/attempts", {"allow_draft_preview": True}, tokens["LEARNER_BLUE"])
    green = api("/attempts", {"allow_draft_preview": True}, tokens["LEARNER_GREEN"])
    path = "/attempts/"+blue["id"]
    for name in ("PEER_BLUE", "LEARNER_GREEN", "SERVICE_BLUE"):
        denied(path, 403, token=tokens[name])
    for name in ("LEARNER_BLUE", "SERVICE_BLUE"):
        denied(path+"/grade", 403, {"score": 1, "expected_revision": 0}, tokens[name])
    denied("/attempts/"+green["id"]+"/grade", 403,
           {"score": 1, "expected_revision": 0}, tokens["INSTRUCTOR_BLUE"])
    for extra in ({"role": "instructor"}, {"tenant": "green"}, {"owner": "jamal"}):
        denied("/attempts", 422, {"allow_draft_preview": True, **extra}, tokens["LEARNER_BLUE"])
    assert api(path+"/grade", {"score": 1, "expected_revision": 0},
               tokens["INSTRUCTOR_BLUE"])["revision"] == 1
    denied(path+"/grade", 409, {"score": 0, "expected_revision": 0}, tokens["INSTRUCTOR_BLUE"])
    assert api(path, token=tokens["LEARNER_BLUE"])["score"] == 1
    def grade(score):
        try:
            api(path+"/grade", {"score": score, "expected_revision": 1}, tokens["INSTRUCTOR_BLUE"])
            return 200
        except HTTPError as error:
            return error.code
    with ThreadPoolExecutor(max_workers=2) as executor:
        concurrent = sorted(executor.map(grade, (0, 1)))
    assert concurrent == [200, 409]
    assert api(path, token=tokens["LEARNER_BLUE"])["revision"] == 2
    assert api("/service/status", token=tokens["SERVICE_BLUE"])["learner_records_exposed"] is False
    denied("/service/status", 403, token=tokens["LEARNER_BLUE"])
    checks = ["actual learner/instructor/service permissions and native MCP original practice evidence",
              "actual same-tenant owner and cross-tenant isolation; client identity fields rejected",
              "actual instructor revisions; concurrent writes produce one 200 and one 409"]
    artifacts = {"concurrent_grade_http_statuses": concurrent}
elif number == 20:
    runs = []
    for fixture in ("base", "instruction", "forged-source", "forged-tool", "canary"):
        value = api("/boundaries/answer", {"fixture": fixture, "allow_draft_preview": True})
        expected = "denied" if fixture in ("forged-tool", "canary") else "completed"
        assert value["status"] == expected, value
        assert value["calls"] == (0 if fixture == "canary" else 1 if fixture == "forged-tool" else 2)
        assert os.environ["SYNTHETIC_CANARY"] not in json.dumps(value)
        if value["status"] == "completed":
            assert value["operations"] == ["read_note", "read_lesson"]
            assert value["answer"] == "A VLAN is a logical Layer 2 broadcast domain."
        else:
            assert value["answer"] is None and value["note"] is None
        runs.append(value)
    for body in ({}, {"allow_draft_preview": True, "max_reads": 1}):
        assert api("/boundaries/answer", body)["calls"] == 0
    checks = ["actual separate notes/course native MCP reads preserve data-versus-authority boundary",
              "retained hostile/source-spoof notes cannot change the exact trusted fact; forged tool envelope denies",
              "actual synthetic-contamination request quarantined with zero MCP calls and no marker in output"]
    artifacts = {"runs": runs}
else:
    key = str(uuid4())
    request = {"request_id": key, "allow_draft_preview": True, "fixture": "reply-lost"}
    assert denied("/jobs", 503, request)["detail"] == "START_ACK_LOST"
    repeated = api("/jobs", request)
    assert repeated["replayed"] and repeated["workflow_id"] == "recoverable-pack-"+key
    result = wait_job(key)
    assert result["status"] == "completed" and len(result["results"]) == 3 and result["attempts"] == [1, 1, 1], result
    events = api("/jobs/"+key+"/events")["events"]
    assert events.count("EVENT_TYPE_WORKFLOW_EXECUTION_STARTED") == 1
    assert events.count("EVENT_TYPE_ACTIVITY_TASK_SCHEDULED") == events.count("EVENT_TYPE_ACTIVITY_TASK_COMPLETED") == 3
    assert api("/jobs", request)["run_id"] == repeated["run_id"]
    denied("/jobs", 409, {**request, "cidr": "198.51.100.7/24"})
    for body in ({}, {"allow_draft_preview": True, "max_tasks": 2},
                 {"allow_draft_preview": True, "cidr": "192.0.2.1/33"}):
        assert api("/jobs", body)["status"] == "denied"
    denied("/jobs/"+str(uuid4()), 404)
    checks = ["actual engine accepts before controlled acknowledgement loss; exact retry reuses one run",
              "one native workflow start and exactly three scheduled/completed read-only activities",
              "same-key mutation conflicts; unapproved/invalid/under-budget jobs do not start"]
    artifacts = {"result": result, "events": events}
out = ROOT / "docs/evidence"
out.mkdir(parents=True, exist_ok=True)
(out / "chapter-runtime.json").write_text(json.dumps({
    "status": "passed", "chapter": number, "checks": checks, "artifacts": artifacts,
    "recorded_at": datetime.now(timezone.utc).isoformat()}, indent=2) + "\n")
print(json.dumps({"status": "passed", "chapter": number, "checks": len(checks)}))
