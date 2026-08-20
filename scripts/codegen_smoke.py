"""Live smoke test for the codegen agent — run before the WebSocket layer exists.

Provisions (or reuses) a sandbox via the modal-express API, runs the codegen agent on a
prompt, streams its tool events, and prints the preview URL + files changed.

Usage (backend must be running; see backend/modal-express):
  PYTHONPATH=src python -m scripts.codegen_smoke "build a coffee shop landing page" --provision
  PYTHONPATH=src python -m scripts.codegen_smoke "make the hero bigger" --sandbox-id sb_123 --intent MODIFY

Requires the engine env (OPENAI_API_KEY / GEMINI_API_KEY) + SANDBOX_API_BASE_URL.
"""

from __future__ import annotations

import argparse
import asyncio

from n0_pipeline.agents.codegen.service import codegen_agent
from n0_pipeline.gateway.sandbox_gateway import sandbox_gateway


def _on_event(event: dict) -> None:
    t = event.get("type")
    if t == "tool":
        print(f"  · tool {event['name']}" + (f"  {event['path']}" if event.get("path") else ""))
    elif t == "status":
        print(f"  … {event.get('stage')} ({event.get('model')})")
    elif t == "done":
        print(f"  ✓ {event.get('summary')}")
    elif t == "error":
        print(f"  ! {event.get('error')}")


async def _provision(prompt: str) -> tuple[str, str | None]:
    print("Provisioning sandbox via /projects …")
    project = await sandbox_gateway.create_project(prompt=prompt, name="codegen-smoke")
    pid = project["id"]
    sb = await sandbox_gateway.provision_sandbox(pid)
    print(f"  project={pid}  sandbox={sb.get('sandboxId')}  preview={sb.get('previewUrl')}")
    return sb["sandboxId"], sb.get("previewUrl")


async def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("prompt")
    ap.add_argument("--sandbox-id", default=None, help="reuse an existing sandbox")
    ap.add_argument("--provision", action="store_true", help="provision a new project sandbox")
    ap.add_argument("--intent", default="BUILD", choices=["BUILD", "MODIFY", "DEBUG"])
    args = ap.parse_args()

    preview_url = None
    sandbox_id = args.sandbox_id
    if not sandbox_id:
        if not args.provision:
            ap.error("pass --sandbox-id <id> or --provision")
        sandbox_id, preview_url = await _provision(args.prompt)

    print(f"\nRunning codegen agent (intent={args.intent}) on sandbox {sandbox_id} …")
    result = await codegen_agent.run(
        sandbox_id=sandbox_id, brief=args.prompt, intent=args.intent, on_event=_on_event,
    )

    print("\n── Result ─────────────────────────────")
    print(f"ok={result.ok}  steps={result.steps}  model={result.model}")
    print(f"summary: {result.summary}")
    print(f"files_changed ({len(result.files_changed)}):")
    for f in result.files_changed:
        print(f"  - {f}")
    if result.error:
        print(f"error: {result.error}")
    if preview_url:
        print(f"\nPreview: {preview_url}")
    await sandbox_gateway.aclose()


if __name__ == "__main__":
    asyncio.run(main())
