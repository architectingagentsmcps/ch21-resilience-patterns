import asyncio
from datetime import timedelta
import logging
import os
from uuid import UUID

from fastapi import HTTPException
from temporalio.api.enums.v1 import EventType
from temporalio.client import Client, WorkflowExecutionStatus
from temporalio.common import WorkflowIDReusePolicy
from temporalio.exceptions import WorkflowAlreadyStartedError
from temporalio.service import RPCError, RPCStatusCode

from .capabilities import read_lesson, list_practice
from .corpus import PilotError
from .job_commands import fingerprint, initialize, lose_ack_once, read_command, record_intent
from .lab_contracts import Operation, validate_operation, verify_result
from .network_math import calculate_ipv4
from .resilience_models import JobIn, JobOut, JobEvents
from .schemas import ErrorOut

MCP_TOOLS = [read_lesson, list_practice, calculate_ipv4]
logger = logging.getLogger(__name__)


async def connect():
    try:
        return await asyncio.wait_for(Client.connect(os.environ.get(
            "TEMPORAL_ADDRESS", "temporal:7233")), timeout=5)
    except (RuntimeError, RPCError, OSError, TimeoutError) as exc:
        logger.error("Job engine unavailable (%s)", type(exc).__name__)
        raise PilotError("TEMPORAL_UNAVAILABLE") from exc


async def describe(client, identity):
    handle = client.get_workflow_handle("recoverable-pack-" + str(identity))
    try:
        return handle, await handle.describe(rpc_timeout=timedelta(seconds=5))
    except RPCError as exc:
        if exc.status == RPCStatusCode.NOT_FOUND:
            return handle, None
        raise PilotError("TEMPORAL_UNAVAILABLE") from exc


def register(app, database, compare_handler, feature_tools):
    errors = {404: {"model": ErrorOut}, 409: {"model": ErrorOut}, 503: {"model": ErrorOut}}

    @app.post("/jobs", response_model=JobOut, responses=errors)
    async def start(request: JobIn):
        """Persist intent before starting; use one immutable engine ID and reconcile identical retries."""
        reason = ("DRAFT_PREVIEW_APPROVAL_REQUIRED" if not request.allow_draft_preview else
                  "TASK_BUDGET_EXHAUSTED" if request.max_tasks != 3 else None)
        try:
            validate_operation(Operation(name="calculate_ipv4", arguments={"cidr": request.cidr}))
        except PilotError:
            reason = reason or "INVALID_JOB_ARGUMENTS"
        if reason:
            return JobOut(status="denied", reason_code=reason)
        row = record_intent(database(), request)
        client = feature_tools or await connect()
        identity = "recoverable-pack-" + str(request.request_id)
        replayed = False
        try:
            handle = await client.start_workflow("RecoverablePack", row["request"], id=identity,
                task_queue="ccna-recoverable-packs", id_reuse_policy=WorkflowIDReusePolicy.REJECT_DUPLICATE,
                memo={"fingerprint": row["fingerprint"]}, rpc_timeout=timedelta(seconds=5))
            run_id = handle.first_execution_run_id
        except WorkflowAlreadyStartedError:
            _, info = await describe(client, request.request_id)
            if info is None or (await info.memo()).get("fingerprint") != row["fingerprint"]:
                raise PilotError("JOB_ENGINE_IDENTITY_MISMATCH")
            run_id, replayed = info.run_id, True
        except RPCError as exc:
            raise PilotError("START_OUTCOME_UNCERTAIN") from exc
        if request.fixture == "reply-lost" and lose_ack_once(database(), request.request_id):
            raise HTTPException(503, "START_ACK_LOST")
        return JobOut(status="running", reason_code="EXISTING_EXECUTION" if replayed else "JOB_ACCEPTED",
                      workflow_id=identity, run_id=run_id, replayed=replayed)

    @app.get("/jobs/{identity}", response_model=JobOut, responses=errors)
    async def result(identity: UUID):
        row = read_command(database(), identity)
        client = feature_tools or await connect()
        handle, info = await describe(client, identity)
        if info is None:
            return JobOut(status="pending", reason_code="INTENT_RECORDED_START_NOT_OBSERVED",
                          workflow_id=handle.id)
        if (await info.memo()).get("fingerprint") != row["fingerprint"]:
            raise PilotError("JOB_ENGINE_IDENTITY_MISMATCH")
        if info.status == WorkflowExecutionStatus.RUNNING:
            return JobOut(status="running", reason_code="JOB_RUNNING", workflow_id=handle.id, run_id=info.run_id)
        if info.status != WorkflowExecutionStatus.COMPLETED:
            return JobOut(status="failed", reason_code="ENGINE_" + info.status.name,
                          workflow_id=handle.id, run_id=info.run_id)
        try:
            output = JobOut.model_validate(await asyncio.wait_for(handle.result(), timeout=5))
            payload = row["request"]
            if (fingerprint(payload) != row["fingerprint"]
                    or database().snapshot()["metadata"]["corpus_sha256"] != payload["corpus_sha256"]):
                raise PilotError("JOB_SOURCE_OR_INTENT_CHANGED")
            if (output.status not in ("completed", "failed") or len(output.results) != len(output.attempts)
                    or any(type(n) is not int or not 1 <= n <= 3 for n in output.attempts)
                    or (output.status == "completed" and (
                        len(output.results) != 3 or output.reason_code != "RECOVERED_PACK_VERIFIED"))
                    or (output.status == "failed" and len(output.results) >= 3)):
                raise ValueError("Invalid activity inventory")
            for name, value in zip(("read_lesson", "list_practice", "calculate_ipv4"), output.results):
                verify_result(database(), Operation(name=name, arguments=(
                    {"cidr": payload["cidr"]} if name == "calculate_ipv4"
                    else {"document_id": payload["document_id"]})), value)
            return output.model_copy(update={"workflow_id": handle.id, "run_id": info.run_id})
        except (ValueError, TimeoutError) as exc:
            raise PilotError("JOB_OUTPUT_INVALID") from exc
        except RPCError as exc:
            raise PilotError("TEMPORAL_UNAVAILABLE") from exc

    @app.get("/jobs/{identity}/events", response_model=JobEvents, responses=errors)
    async def events(identity: UUID):
        read_command(database(), identity)
        handle, info = await describe(feature_tools or await connect(), identity)
        if info is None:
            return JobEvents(workflow_id=handle.id, events=[], pending_attempts=[])
        try:
            history = await asyncio.wait_for(handle.fetch_history(), timeout=5)
        except (RPCError, TimeoutError) as exc:
            raise PilotError("TEMPORAL_UNAVAILABLE") from exc
        return JobEvents(workflow_id=handle.id,
            events=[EventType.Name(event.event_type) for event in history.events],
            pending_attempts=[item.attempt for item in info.raw_description.pending_activities])
