"""Network-free tests for the sandbox gateway — assert exact request shapes against
the modal-express API contract, using an httpx MockTransport."""

from __future__ import annotations

import asyncio
import json

import httpx
import pytest

from n0_pipeline.gateway.sandbox_gateway import SandboxError, SandboxGateway


def _gateway(handler):
    gw = SandboxGateway()
    gw._client = httpx.AsyncClient(
        transport=httpx.MockTransport(handler),
        base_url="http://test/api",
        headers={"content-type": "application/json"},
    )
    return gw


def test_write_file_puts_path_and_content():
    seen = {}

    def handler(req: httpx.Request) -> httpx.Response:
        seen["method"] = req.method
        seen["path"] = req.url.path
        seen["body"] = json.loads(req.content)
        return httpx.Response(200, json={"path": "/workspace/repo/x.tsx", "bytes": 12})

    gw = _gateway(handler)
    out = asyncio.run(gw.write_file("sb1", "/workspace/repo/x.tsx", "hello world"))
    assert seen["method"] == "PUT"
    assert seen["path"] == "/api/sandboxes/sb1/files"
    assert seen["body"] == {"path": "/workspace/repo/x.tsx", "content": "hello world"}
    assert out["bytes"] == 12


def test_edit_file_patch_replace_shape():
    seen = {}

    def handler(req: httpx.Request) -> httpx.Response:
        seen["method"] = req.method
        seen["body"] = json.loads(req.content)
        return httpx.Response(200, json={"path": "p", "op": "replace", "changed": True})

    gw = _gateway(handler)
    out = asyncio.run(gw.edit_file("sb1", "replace", "/workspace/repo/a.ts",
                                   oldString="foo", newString="bar", replaceAll=False))
    assert seen["method"] == "PATCH"
    assert seen["body"]["op"] == "replace"
    assert seen["body"]["oldString"] == "foo"
    assert seen["body"]["newString"] == "bar"
    assert out["changed"] is True


def test_tree_is_get_with_params():
    seen = {}

    def handler(req: httpx.Request) -> httpx.Response:
        seen["method"] = req.method
        seen["path"] = req.url.path
        seen["query"] = dict(req.url.params)
        return httpx.Response(200, json={"path": "/workspace/repo", "tree": {}, "text": "."})

    gw = _gateway(handler)
    asyncio.run(gw.tree("sb1", "/workspace/repo", depth=2))
    assert seen["method"] == "GET"
    assert seen["path"] == "/api/sandboxes/sb1/tree"
    assert seen["query"]["path"] == "/workspace/repo"
    assert seen["query"]["depth"] == "2"


def test_exec_posts_command_array():
    seen = {}

    def handler(req: httpx.Request) -> httpx.Response:
        seen["body"] = json.loads(req.content)
        return httpx.Response(201, json={"exitCode": 0, "stdout": "ok", "stderr": ""})

    gw = _gateway(handler)
    out = asyncio.run(gw.exec("sb1", ["sh", "-c", "npm run build"], workdir="/workspace/repo"))
    assert seen["body"]["command"] == ["sh", "-c", "npm run build"]
    assert out["exitCode"] == 0


def test_non_2xx_raises_sandbox_error():
    def handler(req: httpx.Request) -> httpx.Response:
        return httpx.Response(400, json={"message": "bad path", "error": "Bad Request",
                                         "statusCode": 400})

    gw = _gateway(handler)
    with pytest.raises(SandboxError) as ei:
        asyncio.run(gw.write_file("sb1", "../escape", "x"))
    assert ei.value.status == 400
    assert "bad path" in ei.value.message
