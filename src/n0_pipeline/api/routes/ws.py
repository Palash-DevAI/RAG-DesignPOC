"""WebSocket AI engine — driven by the Node backend (the middle layer).

Topology:  Frontend ⇄ Node backend ⇄ (this) Python engine

The Node backend connects here, forwards the user's prompt, provisions the sandbox in
parallel, and sends us its id. We run the Prompt Engine pipeline → clarifier gate →
codegen agent and stream events back to Node (which relays them to the browser). We do
NOT provision sandboxes here — Node owns that and pushes us a ``sandbox`` message.

Node → Python:
  {"type":"build",   "prompt": str}
  {"type":"sandbox", "sandbox_id": str|null, "preview_url": str|null}
  {"type":"answers", "answers": [ClarificationAnswer, …]}

Python → Node → Frontend:
  status · tool · tool_result · clarification · assistant · done · error
"""

from __future__ import annotations

import logging
import time
import uuid
from typing import Any

from fastapi import APIRouter, WebSocket, WebSocketDisconnect

from n0_pipeline.agents.codegen.service import codegen_agent
from n0_pipeline.api.routes.engine import _last_user_text, _pipeline
from n0_pipeline.config import get_settings
from n0_pipeline.contracts.clarify import ClarificationAnswer
from n0_pipeline.contracts.engine import EngineRequest, Intent
from n0_pipeline.infra.db import AsyncSessionLocal
from n0_pipeline.prompt_engine.clarify.service import clarification_agent

logger = logging.getLogger("prompt_engine.ws")

router = APIRouter(prefix="/api/v1/engine", tags=["ws"])

_CODE_INTENTS = {Intent.BUILD, Intent.MODIFY, Intent.DEBUG}


async def _send(ws: WebSocket, event: dict[str, Any]) -> None:
    await ws.send_json(event)


async def _safe_send(ws: WebSocket, event: dict[str, Any]) -> None:
    try:
        await ws.send_json(event)
    except Exception:  # noqa: BLE001
        logger.debug("ws send failed", exc_info=True)


async def _recv_until(ws: WebSocket, want: str, holder: dict[str, Any]) -> dict[str, Any] | None:
    """Read messages until one of type ``want`` arrives. A ``sandbox`` message that
    shows up meanwhile (Node provisioned in parallel) is cached into ``holder``."""
    while True:
        msg = await ws.receive_json()
        mtype = msg.get("type")
        if mtype == "sandbox":
            holder["sandbox"] = {"id": msg.get("sandbox_id"), "url": msg.get("preview_url")}
            if want == "sandbox":
                return holder["sandbox"]
        elif mtype == want:
            return msg
        # ignore anything else (e.g. a stray build mid-flow)


@router.websocket("/ws/{session_id}")
async def build_ws(ws: WebSocket, session_id: str) -> None:
    await ws.accept()
    holder: dict[str, Any] = {"sandbox": None}  # connection-cached {id, url} from Node
    try:
        while True:
            msg = await ws.receive_json()
            mtype = msg.get("type")
            if mtype == "sandbox":
                holder["sandbox"] = {"id": msg.get("sandbox_id"), "url": msg.get("preview_url")}
            elif mtype == "build":
                attachments = _normalize_attachments(msg.get("attachments"))
                await _run_flow(ws, session_id, str(msg.get("prompt", "")), holder, attachments)
            # "answers" only arrives inside a flow (handled by _recv_until); ignore here.
    except WebSocketDisconnect:
        return
    except Exception as exc:  # noqa: BLE001
        logger.warning("ws session %s error: %s", session_id, exc)
        await _safe_send(ws, {"type": "error", "error": str(exc)})


def _normalize_attachments(
    raw: Any, *, max_count: int = 4, max_chars: int = 4_000_000
) -> list[dict[str, Any]]:
    """Validate + cap attachments from the frontend into the codegen shape.

    Images only. Accepts camelCase or snake_case keys. Oversized/invalid entries are
    dropped so a bad payload can't blow up the model call or the socket.
    """
    out: list[dict[str, Any]] = []
    for a in (raw or [])[:max_count]:
        if not isinstance(a, dict):
            continue
        data_url = a.get("data_url") or a.get("dataUrl") or ""
        if not (isinstance(data_url, str) and data_url.startswith("data:image/")):
            continue  # images only
        if len(data_url) > max_chars:
            continue  # too large — drop rather than truncate a base64 blob
        media_type = a.get("media_type") or a.get("mediaType")
        if not media_type:
            try:
                media_type = data_url.split(";", 1)[0].split(":", 1)[1]
            except Exception:  # noqa: BLE001
                media_type = "image/png"
        anns = a.get("annotations") if isinstance(a.get("annotations"), list) else []
        # The annotated (marked-up) image — sent ONLY to the interpreter, never the builder.
        annotated = a.get("annotated_url") or a.get("annotatedUrl") or ""
        if not (isinstance(annotated, str) and annotated.startswith("data:image/")
                and len(annotated) <= max_chars):
            annotated = ""
        out.append({
            "kind": "image",
            "name": str(a.get("name") or "image"),
            "media_type": media_type,
            "data_url": data_url,
            "annotated_url": annotated,
            "annotations": anns,
        })
    return out


async def _run_flow(
    ws: WebSocket, session_id: str, prompt: str, holder: dict[str, Any],
    attachments: list[dict[str, Any]] | None = None,
) -> None:
    settings = get_settings()
    if not prompt.strip():
        await _send(ws, {"type": "error", "error": "empty prompt"})
        return

    # First build for this connection = no sandbox cached yet → eligible for clarifier.
    is_first = not (holder.get("sandbox") or {}).get("id")

    await _send(ws, {"type": "status", "stage": "understanding"})
    started = time.perf_counter()
    async with AsyncSessionLocal() as session:
        req = EngineRequest(user_input=prompt, session_id=session_id, has_existing_app=not is_first)
        try:
            engine = await _pipeline.run(
                request=req, session=session, request_id=str(uuid.uuid4()),
                started_at=started, now=started,
            )
        except Exception as exc:  # noqa: BLE001
            await _send(ws, {"type": "error", "error": f"engine: {exc}"})
            return

    intent = engine.classification.intent if engine.classification else Intent.UNKNOWN
    if engine.payload is None:
        await _send(ws, {"type": "error", "error": "request was blocked or produced no payload"})
        return

    brief = _last_user_text(engine) or prompt
    signals = engine.design_signals.model_dump(mode="json") if engine.design_signals else {}

    if intent not in _CODE_INTENTS:
        await _send(ws, {"type": "assistant",
                         "text": f"This looks like a {intent.value.lower()} request, not a build."})
        await _send(ws, {"type": "done", "ok": True, "summary": "", "files_changed": [],
                         "intent": intent.value, "preview_url": (holder.get("sandbox") or {}).get("url")})
        return

    # Clarifier gate — fresh BUILD only.
    if (is_first and intent is Intent.BUILD
            and settings.enable_clarification and clarification_agent.available):
        thread_id = f"clarify:{session_id}:{uuid.uuid4()}"
        payload = await clarification_agent.start(thread_id, brief, intent.value, signals)
        if payload is not None:
            await _send(ws, {"type": "clarification", **payload.model_dump(mode="json")})
            answers_msg = await _recv_until(ws, "answers", holder)  # sandbox cached if it arrives
            answers = (answers_msg or {}).get("answers") or []
            try:
                brief = await clarification_agent.resume(
                    thread_id, [ClarificationAnswer(**a) for a in answers], fallback_prompt=brief,
                )
            except Exception as exc:  # noqa: BLE001
                logger.warning("clarify resume failed: %s", exc)

    # Ensure we have the sandbox Node is provisioning (wait for it if needed).
    if not (holder.get("sandbox") or {}).get("id"):
        await _send(ws, {"type": "status", "stage": "waiting_sandbox"})
        await _recv_until(ws, "sandbox", holder)
    sandbox = holder.get("sandbox") or {}
    sandbox_id = sandbox.get("id")
    if not sandbox_id:
        await _send(ws, {"type": "error", "error": "no sandbox available (provisioning failed)"})
        return

    await _send(ws, {"type": "status", "stage": "generating"})

    async def on_event(ev: dict[str, Any]) -> None:
        if ev.get("type") == "done":  # codegen's internal done — WS sends its own below
            return
        await _safe_send(ws, ev)

    result = await codegen_agent.run(
        sandbox_id=str(sandbox_id), brief=brief, intent=intent.value,
        design_signals=signals, on_event=on_event, attachments=attachments,
    )
    await _send(ws, {
        "type": "done", "ok": result.ok, "summary": result.summary,
        "files_changed": result.files_changed, "intent": intent.value,
        "preview_url": sandbox.get("url"), "sandbox_id": sandbox_id, "error": result.error,
        # Per-build token accounting (input/output/cache_read/cache_write/total/calls,
        # plus cost_usd when MODEL_PRICES is configured) — see TokenUsage.
        "usage": result.usage.to_dict(result.model), "model": result.model,
        "steps": result.steps,
    })
