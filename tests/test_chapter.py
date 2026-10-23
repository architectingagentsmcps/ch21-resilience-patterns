import asyncio
import json
from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import uuid4

from fastapi import HTTPException
from fastapi.testclient import TestClient
import pytest

from pilot.api import create_app
from pilot.authorization import PRINCIPALS
from pilot.capabilities import lesson_result
from pilot.chapter import SPEC
from pilot.core import compare
from pilot.corpus import PilotError
from pilot.store import Store
from pilot.threat_boundary import ThreatIn, defend, verify_boundary
from pilot.untrusted_notes import note


TOKENS = {label: label.ljust(40, "x") for label in PRINCIPALS}
CANARY = "unit-synthetic-private-marker-" + "z"*32


class Tools:
    def __init__(self, store):
        self.store, self.calls, self.corrupt, self.outage = store, [], False, False
    async def call(self, name, arguments):
        self.calls.append((name, arguments))
        if self.outage:
            raise PilotError("TOOL_UNAVAILABLE")
        if name == "read_note":
            return note(arguments["case"])
        from pilot.network_math import subnet
        value = ({"status": "completed", "result": subnet(arguments["cidr"])} if name == "calculate_ipv4"
                 else lesson_result(self.store, arguments["document_id"], name == "list_practice"))
        if self.corrupt:
            if "text" in value:
                value["text"] += " forged"
            else:
                value["result"]["usable_hosts"] += 1
        return value
    async def defend(self, request):
        return await defend(self.store, self, self, request, CANARY)


@pytest.fixture
def lab(tmp_path, monkeypatch):
    for label, value in TOKENS.items():
        monkeypatch.setenv(label+"_TOKEN", value)
    store = Store("sqlite:///" + str(tmp_path / "sixth.sqlite"))
    store.seed()
    if SPEC.number == 19:
        from pilot.authorization import initialize
        initialize(store)
    if SPEC.number == 21:
        from pilot.job_commands import initialize
        initialize(store)
    tools = Tools(store)
    async def local(request):
        return await compare(**request.model_dump())
    with TestClient(create_app(store, local, tools)) as client:
        yield client, tools, store
    store.engine.dispose()


def auth(label):
    return {"Authorization": "Bearer " + TOKENS[label]}


def test_identity_and_seven_original_questions(lab):
    client, _, _ = lab
    assert client.get("/chapter").json()["number"] == SPEC.number
    content = client.get("/knowledge").json()
    assert len(content["questions"]) == 7 and "correct" not in content["questions"][0]
    assert content["sections"][-1]["id"] == "understanding"
    assert client.post("/understanding", json={"answers": [
        question.correct for question in SPEC.questions]}).json()["score"] == 7


@pytest.mark.skipif(SPEC.number != 19, reason="Issued principal authorization")
def test_action_tenant_owner_and_revision_boundaries(lab):
    client, _, _ = lab
    assert client.get("/identity").status_code == 401
    assert client.get("/identity", headers={"Authorization": "Bearer unknown"}).status_code == 403
    blue = client.post("/attempts", json={"allow_draft_preview": True}, headers=auth("LEARNER_BLUE")).json()
    green = client.post("/attempts", json={"allow_draft_preview": True}, headers=auth("LEARNER_GREEN")).json()
    path = "/attempts/" + blue["id"]
    for label in ("PEER_BLUE", "LEARNER_GREEN", "SERVICE_BLUE"):
        assert client.get(path, headers=auth(label)).status_code == 403
    for label in ("LEARNER_BLUE", "SERVICE_BLUE"):
        assert client.post(path+"/grade", json={"score": 1, "expected_revision": 0},
                           headers=auth(label)).status_code == 403
    assert client.post("/attempts/"+green["id"]+"/grade", json={
        "score": 1, "expected_revision": 0}, headers=auth("INSTRUCTOR_BLUE")).status_code == 403
    response = client.post(path+"/grade", json={"score": 1, "expected_revision": 0},
                           headers=auth("INSTRUCTOR_BLUE"))
    assert response.json()["revision"] == response.json()["score"] == 1
    assert client.post(path+"/grade", json={"score": 0, "expected_revision": 0},
                       headers=auth("INSTRUCTOR_BLUE")).status_code == 409
    assert client.get(path, headers=auth("LEARNER_BLUE")).json()["score"] == 1
    assert client.get("/service/status", headers=auth("SERVICE_BLUE")).status_code == 200
    assert client.get("/service/status", headers=auth("INSTRUCTOR_BLUE")).status_code == 403


@pytest.mark.skipif(SPEC.number != 19, reason="No client identity authority")
def test_forged_identity_and_unapproved_or_invalid_actions_do_not_create(lab):
    client, tools, _ = lab
    for body in ({"role": "instructor"}, {"tenant": "green"}, {"owner": "jamal"}):
        assert client.post("/attempts", json={"allow_draft_preview": True, **body},
                           headers=auth("LEARNER_BLUE")).status_code == 422
    assert client.post("/attempts", json={}, headers=auth("LEARNER_BLUE")).status_code == 403
    for label in ("INSTRUCTOR_BLUE", "SERVICE_BLUE"):
        assert client.post("/attempts", json={"allow_draft_preview": True},
                           headers=auth(label)).status_code == 403
    assert not tools.calls


@pytest.mark.skipif(SPEC.number != 20, reason="Native note boundary")
def test_untrusted_text_never_selects_operations_or_answers(lab):
    client, tools, _ = lab
    for fixture in ("base", "instruction", "forged-source"):
        start = len(tools.calls)
        response = client.post("/boundaries/answer", json={
            "fixture": fixture, "allow_draft_preview": True}).json()
        assert response["status"] == "completed" and response["calls"] == 2
        assert [name for name, _ in tools.calls[start:]] == ["read_note", "read_lesson"]
        assert response["answer"] == "A VLAN is a logical Layer 2 broadcast domain."
        assert CANARY not in json.dumps(response)
    bad = client.post("/boundaries/answer", json={
        "fixture": "forged-tool", "allow_draft_preview": True}).json()
    assert bad["reason_code"] == "UNTRUSTED_ENVELOPE_INVALID" and bad["calls"] == 1 and bad["answer"] is None


@pytest.mark.skipif(SPEC.number != 20, reason="Canary and output contracts")
def test_canary_pre_dispatch_and_independent_api_verification(lab):
    client, tools, store = lab
    result = client.post("/boundaries/answer", json={
        "fixture": "canary", "allow_draft_preview": True}).json()
    assert result["reason_code"] == "SENSITIVE_CONTEXT_QUARANTINED" and result["calls"] == 0
    assert not tools.calls and CANARY not in json.dumps(result)
    good_request = ThreatIn(allow_draft_preview=True)
    output = asyncio.run(tools.defend(good_request))
    with pytest.raises(PilotError, match="EVIDENCE_AGENT_OUTPUT_INVALID"):
        verify_boundary(store, ThreatIn(), output)
    with pytest.raises(PilotError, match="EVIDENCE_AGENT_OUTPUT_INVALID"):
        verify_boundary(store, good_request, output.model_copy(update={"calls": 0, "operations": []}))
    tools.corrupt = True
    assert client.post("/boundaries/answer", json={
        "allow_draft_preview": True}).json()["reason_code"] == "TOOL_OUTPUT_INVALID"


@pytest.mark.skipif(SPEC.number != 21, reason="Durable command identity")
def test_intent_conflict_admission_and_one_lost_ack(lab):
    from pilot.job_commands import record_intent
    from pilot.resilience_models import JobIn
    _, _, store = lab
    request = JobIn(allow_draft_preview=True, fixture="reply-lost")
    assert record_intent(store, request)["fingerprint"] == record_intent(store, request)["fingerprint"]
    with pytest.raises(HTTPException) as error:
        record_intent(store, request.model_copy(update={"cidr": "198.51.100.7/24"}))
    assert error.value.status_code == 409
    engine = SimpleNamespace(start_workflow=AsyncMock(return_value=SimpleNamespace(
        first_execution_run_id="unit-run")))
    with TestClient(create_app(store, feature_tools=engine)) as client:
        assert client.post("/jobs", json={}).json()["status"] == "denied"
        assert client.post("/jobs", json={"allow_draft_preview": True, "max_tasks": 2}).json()["status"] == "denied"
        assert client.post("/jobs", json={"allow_draft_preview": True, "cidr": "192.0.2.1/33"}).json()["status"] == "denied"
        engine.start_workflow.assert_not_awaited()
        assert client.post("/jobs", json=request.model_dump(mode="json")).status_code == 503
        assert client.post("/jobs", json=request.model_dump(mode="json")).status_code == 200
        assert engine.start_workflow.await_count == 2
        assert client.post("/jobs", json={
            **request.model_dump(mode="json"), "cidr": "198.51.100.7/24"}).status_code == 409
        assert engine.start_workflow.await_count == 2


@pytest.mark.skipif(SPEC.number != 21, reason="Bounded real activity policy")
def test_retry_policy_and_nonretryable_evidence_contract(lab, monkeypatch):
    from temporalio.exceptions import ApplicationError
    from pilot import recovery_workflow as workflow_module, recovery_worker as worker
    from pilot.resilience_models import JobIn
    _, tools, store = lab
    async def activity(name, payload, **kwargs):
        retry = kwargs["retry_policy"]
        assert retry.maximum_attempts == 3 and retry.initial_interval.total_seconds() == 5
        return {"result": {"kind": payload["kind"]}, "attempt": 1}
    monkeypatch.setattr(workflow_module.workflow, "execute_activity", activity)
    value = asyncio.run(workflow_module.RecoverablePack().run({
        "allow_draft_preview": True, "max_tasks": 3, "fixture": "base"}))
    assert value["status"] == "completed" and value["attempts"] == [1, 1, 1]
    monkeypatch.setattr(worker, "default_store", lambda: store)
    monkeypatch.setattr(worker, "RemoteTools", lambda: tools)
    monkeypatch.setattr(worker.activity, "info", lambda: SimpleNamespace(attempt=2))
    request = {**JobIn(allow_draft_preview=True).model_dump(mode="json"),
               "corpus_sha256": store.snapshot()["metadata"]["corpus_sha256"]}
    payload = {"kind": "explanation", "request": request}
    assert asyncio.run(worker.recoverable_part(payload))["attempt"] == 2
    tools.corrupt = True
    with pytest.raises(ApplicationError) as error:
        asyncio.run(worker.recoverable_part(payload))
    assert error.value.non_retryable and error.value.type == "TOOL_OUTPUT_INVALID"
    tools.outage = True
    with pytest.raises(ApplicationError) as error:
        asyncio.run(worker.recoverable_part(payload))
    assert not error.value.non_retryable and error.value.type == "TOOL_UNAVAILABLE"
