"""Network-free tests for the codegen agent's tool loop.

We fake the LLM (scripted tool calls) and the sandbox gateway, so the loop runs offline.
Asserts: files get written, the loop stops on `finish`, files_changed is tracked, and a
tool error is fed back without crashing the run.
"""

from __future__ import annotations

import asyncio
import json
import os
from types import SimpleNamespace

os.environ.setdefault("OPENAI_API_KEY", "sk-test-dummy-key-for-offline-smoke")

import pytest

from n0_pipeline.agents.codegen import service as svc
from n0_pipeline.gateway.sandbox_gateway import SandboxError, sandbox_gateway


@pytest.fixture(autouse=True)
def _no_dev_restart(monkeypatch):
    """run() restarts the sandbox dev server after successful builds — keep tests
    offline by recording the call instead of hitting the backend."""
    calls: list[str] = []

    async def _fake(sandbox_id: str) -> dict:
        calls.append(sandbox_id)
        return {"restarted": True, "waitedMs": 1}

    monkeypatch.setattr(sandbox_gateway, "restart_dev", _fake)
    return calls


# ── Fake LLM (OpenAI tool-calling shape) ─────────────────────────────────────────
def _tc(call_id: str, name: str, args: dict):
    return SimpleNamespace(id=call_id, type="function",
                           function=SimpleNamespace(name=name, arguments=json.dumps(args)))


def _resp(content=None, tool_calls=None):
    msg = SimpleNamespace(content=content, tool_calls=tool_calls)
    return SimpleNamespace(choices=[SimpleNamespace(message=msg)])


class _FakeCompletions:
    def __init__(self, scripted): self._scripted = scripted; self.i = 0; self.calls = []

    async def create(self, **kw):
        self.calls.append(kw)
        r = self._scripted[self.i]
        self.i += 1
        return r


class _FakeClient:
    def __init__(self, scripted): self._completions = _FakeCompletions(scripted)

    def with_options(self, **_kw): return self

    @property
    def chat(self): return SimpleNamespace(completions=self._completions)


def _patch(monkeypatch, scripted):
    monkeypatch.setattr(svc, "_select_model",
                        lambda intent: (_FakeClient(scripted), "fake-model", "openai"))


async def _ok_write(_sid, path, content):  # gateway.write_file stub
    return {"path": path, "bytes": len(content)}


async def _ok_tree(_sid, *a, **k):
    return {"text": "repo\n  apps/web/src/routes/index.tsx"}


def test_codegen_writes_then_finishes(monkeypatch):
    monkeypatch.setattr(sandbox_gateway, "tree", _ok_tree)
    monkeypatch.setattr(sandbox_gateway, "write_file", _ok_write)
    _patch(monkeypatch, [
        _resp(tool_calls=[_tc("1", "list_tree", {"path": ""})]),
        _resp(tool_calls=[_tc("2", "write_file",
                              {"path": "apps/web/src/routes/index.tsx",
                               "content": "export default function Home(){return null}"})]),
        _resp(tool_calls=[_tc("3", "finish", {"summary": "Built the landing page"})]),
    ])

    out = asyncio.run(svc.codegen_agent.run("sb1", "build a coffee shop landing page"))
    assert out.ok is True
    assert out.summary == "Built the landing page"
    assert out.steps == 3
    assert "/workspace/repo/apps/web/src/routes/index.tsx" in out.files_changed


def test_codegen_restarts_dev_after_build_with_changes(monkeypatch, _no_dev_restart):
    monkeypatch.setattr(sandbox_gateway, "write_file", _ok_write)
    _patch(monkeypatch, [
        _resp(tool_calls=[_tc("1", "write_file",
                              {"path": "apps/web/src/routes/index.tsx", "content": "x"})]),
        _resp(tool_calls=[_tc("2", "finish", {"summary": "done"})]),
    ])
    out = asyncio.run(svc.codegen_agent.run("sb1", "build"))
    assert out.ok is True
    assert _no_dev_restart == ["sb1"]          # preview refreshed exactly once


def test_codegen_no_restart_when_nothing_changed(monkeypatch, _no_dev_restart):
    _patch(monkeypatch, [_resp(content="Nothing to do.")])
    out = asyncio.run(svc.codegen_agent.run("sb1", "noop"))
    assert out.ok is True
    assert _no_dev_restart == []               # no files written → no restart churn


def test_codegen_restart_failure_is_fail_open(monkeypatch):
    async def _boom(_sid):
        raise SandboxError(502, "restart timeout")

    monkeypatch.setattr(sandbox_gateway, "restart_dev", _boom)
    monkeypatch.setattr(sandbox_gateway, "write_file", _ok_write)
    _patch(monkeypatch, [
        _resp(tool_calls=[_tc("1", "write_file",
                              {"path": "apps/web/src/routes/index.tsx", "content": "x"})]),
        _resp(tool_calls=[_tc("2", "finish", {"summary": "done"})]),
    ])
    out = asyncio.run(svc.codegen_agent.run("sb1", "build"))
    assert out.ok is True                      # a restart hiccup never fails the build


def test_codegen_recovers_from_tool_error(monkeypatch):
    async def _boom(_sid, *a, **k):
        raise SandboxError(400, "bad path")

    monkeypatch.setattr(sandbox_gateway, "write_file", _boom)
    _patch(monkeypatch, [
        _resp(tool_calls=[_tc("1", "write_file", {"path": "x", "content": "y"})]),
        _resp(tool_calls=[_tc("2", "finish", {"summary": "recovered"})]),
    ])

    out = asyncio.run(svc.codegen_agent.run("sb1", "build x"))
    assert out.ok is True                      # tool error fed back, not raised
    assert out.summary == "recovered"
    assert out.files_changed == []             # the failed write isn't tracked


def test_codegen_run_cmd_allowlist_when_configured(monkeypatch):
    # Allowlist is OPT-IN (empty default = no filter). When set, non-matching commands
    # are refused without touching the sandbox.
    from n0_pipeline.config import get_settings
    monkeypatch.setattr(get_settings(), "codegen_run_cmd_allowlist", ["npm run build"])
    calls = {"exec": 0}

    async def _exec(_sid, command, workdir=None):
        calls["exec"] += 1
        return {"exitCode": 0, "stdout": "ok", "stderr": ""}

    monkeypatch.setattr(sandbox_gateway, "exec", _exec)
    _patch(monkeypatch, [
        _resp(tool_calls=[_tc("1", "run_cmd", {"command": "rm -rf /"})]),       # refused
        _resp(tool_calls=[_tc("2", "run_cmd", {"command": "npm run build"})]),  # allowed
        _resp(tool_calls=[_tc("3", "finish", {"summary": "done"})]),
    ])

    out = asyncio.run(svc.codegen_agent.run("sb1", "verify"))
    assert out.ok is True
    assert calls["exec"] == 1  # only the allowlisted command executed


def test_codegen_run_cmd_no_filter_by_default(monkeypatch):
    # Default (empty allowlist) → any command runs.
    calls = {"exec": 0}

    async def _exec(_sid, command, workdir=None):
        calls["exec"] += 1
        return {"exitCode": 0, "stdout": "ok", "stderr": ""}

    monkeypatch.setattr(sandbox_gateway, "exec", _exec)
    _patch(monkeypatch, [
        _resp(tool_calls=[_tc("1", "run_cmd", {"command": "pnpm install"})]),
        _resp(tool_calls=[_tc("2", "finish", {"summary": "done"})]),
    ])

    out = asyncio.run(svc.codegen_agent.run("sb1", "verify"))
    assert out.ok is True
    assert calls["exec"] == 1


def test_codegen_finish_via_plain_text(monkeypatch):
    # Model returns prose with no tool call → loop ends, content becomes the summary.
    _patch(monkeypatch, [_resp(content="All set — nothing to change.")])
    out = asyncio.run(svc.codegen_agent.run("sb1", "noop"))
    assert out.ok is True
    assert "All set" in out.summary


# ── Fake Anthropic (native Messages API shape) ───────────────────────────────────
def _ablk_text(text):
    return SimpleNamespace(type="text", text=text)


def _ablk_tool(tool_id, name, inp):
    return SimpleNamespace(type="tool_use", id=tool_id, name=name, input=inp)


def _aresp(content, stop_reason):
    usage = SimpleNamespace(input_tokens=10, output_tokens=5,
                            cache_read_input_tokens=0, cache_creation_input_tokens=0)
    return SimpleNamespace(content=content, stop_reason=stop_reason, usage=usage)


class _FakeMessages:
    def __init__(self, scripted): self._scripted = scripted; self.i = 0; self.calls = []

    async def create(self, **kw):
        import copy
        self.calls.append(copy.deepcopy(kw))  # snapshot: messages list is mutated after
        r = self._scripted[self.i]
        self.i += 1
        return r


class _FakeAnthropic:
    def __init__(self, scripted): self.messages = _FakeMessages(scripted)

    def with_options(self, **_kw): return self


def _patch_anthropic(monkeypatch, scripted):
    fc = _FakeAnthropic(scripted)
    monkeypatch.setattr(svc, "_select_model",
                        lambda intent: (fc, "claude-sonnet-4-6", "anthropic"))
    return fc


# ── Model routing (Bedrock Claude ids → AnthropicBedrock client) ─────────────────
def _fake_settings(build="global.anthropic.claude-sonnet-5",
                   edit="global.anthropic.claude-haiku-4-5-20251001-v1:0"):
    return SimpleNamespace(codegen_build_model=build, codegen_edit_model=edit)


def test_select_model_routes_bedrock_ids_to_bedrock_client(monkeypatch):
    sentinel = object()
    monkeypatch.setattr(svc, "get_settings", _fake_settings)
    monkeypatch.setattr(svc, "get_anthropic_bedrock_client", lambda: sentinel)
    client, model, provider = svc._select_model("BUILD")
    assert client is sentinel and provider == "anthropic"
    assert model == "global.anthropic.claude-sonnet-5"
    client, model, provider = svc._select_model("MODIFY")   # edit tier too
    assert client is sentinel and provider == "anthropic"
    assert model.startswith("global.anthropic.claude-haiku")


# ── Token accounting ─────────────────────────────────────────────────────────────
def test_usage_totals_across_steps_anthropic(monkeypatch):
    monkeypatch.setattr(sandbox_gateway, "write_file", _ok_write)
    events = []
    _patch_anthropic(monkeypatch, [
        _aresp([_ablk_tool("t1", "write_file",
                           {"path": "apps/web/src/routes/index.tsx", "content": "x"})], "tool_use"),
        _aresp([_ablk_tool("t2", "finish", {"summary": "done"})], "tool_use"),
    ])
    out = asyncio.run(svc.codegen_agent.run("sb1", "build", on_event=events.append))
    # _FakeMessages reports usage per call; two calls → summed, not overwritten.
    assert out.usage.calls == 2
    assert out.usage.input > 0 and out.usage.output > 0
    assert out.usage.total == (out.usage.input + out.usage.output
                               + out.usage.cache_read + out.usage.cache_write)
    done = [e for e in events if e.get("type") == "done"][-1]
    assert done["usage"]["total"] == out.usage.total


def test_usage_reported_even_when_run_fails(monkeypatch):
    """A crashed build must still report what it already spent."""
    class _Boom:
        def __init__(self): self.messages = self; self.n = 0
        def with_options(self, **_k): return self

        async def create(self, **_kw):
            self.n += 1
            if self.n == 1:
                return _aresp([_ablk_tool("t1", "list_tree", {"path": ""})], "tool_use")
            raise RuntimeError("provider exploded")

    monkeypatch.setattr(sandbox_gateway, "tree", _ok_tree)
    monkeypatch.setattr(svc, "_select_model", lambda intent: (_Boom(), "claude-x", "anthropic"))
    out = asyncio.run(svc.codegen_agent.run("sb1", "build"))
    assert out.ok is False and out.error
    assert out.usage.calls == 1 and out.usage.total > 0     # partial spend preserved


def test_cost_usd_none_without_configured_prices():
    u = svc.TokenUsage(input=1_000_000, output=1_000_000)
    assert u.cost_usd("some-model") is None                 # never guesses a price
    assert "cost_usd" not in u.to_dict("some-model")


def test_cost_usd_uses_configured_prices(monkeypatch):
    from types import SimpleNamespace as NS
    monkeypatch.setattr(svc, "get_settings",
                        lambda: NS(model_prices={"m1": {"input": 5.0, "output": 25.0}}))
    u = svc.TokenUsage(input=1_000_000, output=200_000)
    assert u.cost_usd("m1") == 10.0                          # 5.00 + 0.2*25 = 10.00


def test_anthropic_loop_retries_without_temperature(monkeypatch):
    """Claude 5 rejects `temperature` (400). The loop must drop it and retry."""
    scripted = [_aresp([_ablk_tool("t1", "finish", {"summary": "done"})], "tool_use")]
    fc = _FakeAnthropic(scripted)
    orig_create = fc.messages.create
    seen_kwargs = []

    async def _create(**kw):
        seen_kwargs.append(kw)
        if "temperature" in kw:
            raise RuntimeError("400: `temperature` is deprecated for this model.")
        return await orig_create(**kw)

    fc.messages.create = _create
    monkeypatch.setattr(svc, "_select_model", lambda intent: (fc, "global.anthropic.claude-opus-5", "anthropic"))
    out = asyncio.run(svc.codegen_agent.run("sb1", "build a page"))
    assert out.ok is True and out.summary == "done"
    assert "temperature" in seen_kwargs[0]          # first try includes it
    assert "temperature" not in seen_kwargs[-1]     # retry dropped it


def test_select_model_bedrock_falls_back_to_openai_without_token(monkeypatch):
    monkeypatch.setattr(svc, "get_settings", _fake_settings)
    monkeypatch.setattr(svc, "get_anthropic_bedrock_client", lambda: None)
    fake_oai = object()
    monkeypatch.setattr(svc, "get_chat_client", lambda p: (fake_oai, "gpt-x", "openai"))
    client, model, provider = svc._select_model("BUILD")
    assert client is fake_oai and provider == "openai" and model == "gpt-x"


def test_codegen_anthropic_writes_then_finishes(monkeypatch):
    monkeypatch.setattr(sandbox_gateway, "tree", _ok_tree)
    monkeypatch.setattr(sandbox_gateway, "write_file", _ok_write)
    fc = _patch_anthropic(monkeypatch, [
        _aresp([_ablk_tool("t1", "list_tree", {"path": ""})], "tool_use"),
        _aresp([_ablk_tool("t2", "write_file",
                           {"path": "apps/web/src/routes/index.tsx", "content": "export default 1"})], "tool_use"),
        _aresp([_ablk_tool("t3", "finish", {"summary": "Built the landing page"})], "tool_use"),
    ])
    out = asyncio.run(svc.codegen_agent.run("sb1", "build a landing page"))
    assert out.ok is True and out.provider == "anthropic"
    assert out.summary == "Built the landing page"
    assert out.steps == 3
    assert "/workspace/repo/apps/web/src/routes/index.tsx" in out.files_changed
    # Prompt caching is wired: system + tools + a rolling conversation breakpoint.
    last = fc.messages.calls[-1]
    assert last["system"][0]["cache_control"] == {"type": "ephemeral"}
    assert last["tools"][-1]["cache_control"] == {"type": "ephemeral"}
    assert last["messages"][-1]["content"][-1].get("cache_control") == {"type": "ephemeral"}


def test_codegen_anthropic_parallel_tools(monkeypatch):
    reads = []

    async def _read(_sid, path, **k):
        reads.append(path)
        return {"totalLines": 1, "content": "x"}

    monkeypatch.setattr(sandbox_gateway, "read_file", _read)
    _patch_anthropic(monkeypatch, [
        # one turn requesting TWO reads → executed concurrently
        _aresp([_ablk_tool("t1", "read_file", {"path": "a.tsx"}),
                _ablk_tool("t2", "read_file", {"path": "b.tsx"})], "tool_use"),
        _aresp([_ablk_text("All read.")], "end_turn"),
    ])
    out = asyncio.run(svc.codegen_agent.run("sb1", "read two files"))
    assert out.ok is True
    assert {p.split("/")[-1] for p in reads} == {"a.tsx", "b.tsx"}
    assert out.steps == 2
    assert "All read" in out.summary


# ── Attachments (vision) ─────────────────────────────────────────────────────────
_ATT = [{"kind": "image", "media_type": "image/png",
         "data_url": "data:image/png;base64,AAAA",
         "annotations": [{"type": "circle", "text": "make this red"}]}]


def _patch_interpreter(monkeypatch, spec):
    from n0_pipeline.agents.codegen import annotate

    async def _fake(*a, **k):
        return spec
    monkeypatch.setattr(annotate, "interpret_annotations", _fake)


def test_codegen_openai_attachment_image_part(monkeypatch):
    _patch_interpreter(monkeypatch, None)  # no spec → falls back to text summary
    fc = _FakeClient([_resp(tool_calls=[_tc("1", "finish", {"summary": "done"})])])
    monkeypatch.setattr(svc, "_select_model",
                        lambda intent: (fc, "gemini-3.1-pro-preview", "gemini"))
    out = asyncio.run(svc.codegen_agent.run("sb1", "build", attachments=_ATT))
    assert out.ok is True
    user = fc._completions.calls[0]["messages"][1]["content"]
    assert isinstance(user, list)
    assert any(p.get("type") == "image_url" for p in user)
    assert any(p.get("type") == "text" for p in user)
    assert "mark" in user[0]["text"].lower()  # annotation summary folded into brief


def test_codegen_builder_gets_clean_not_annotated(monkeypatch):
    # The builder must receive the CLEAN image + the interpreted spec — never the marks.
    _patch_interpreter(monkeypatch, "1. Make the CTA red. Leave everything else unchanged.")
    fc = _FakeClient([_resp(tool_calls=[_tc("1", "finish", {"summary": "done"})])])
    monkeypatch.setattr(svc, "_select_model", lambda intent: (fc, "gemini-x", "gemini"))
    atts = [{"kind": "image", "media_type": "image/png",
             "data_url": "data:image/png;base64,CLEANONLY",
             "annotated_url": "data:image/png;base64,MARKEDONLY",
             "annotations": [{"type": "circle", "text": "make this red"}]}]
    out = asyncio.run(svc.codegen_agent.run("sb1", "build", attachments=atts))
    assert out.ok is True
    dump = json.dumps(fc._completions.calls[0]["messages"][1]["content"])
    assert "CLEANONLY" in dump and "MARKEDONLY" not in dump   # builder never sees the marks
    assert "USER'S REQUESTED CHANGES" in dump


def test_interpret_annotations_uses_marked_image():
    from n0_pipeline.agents.codegen.annotate import interpret_annotations
    fc = _FakeClient([_resp(content="1. Make the button red. Leave everything else unchanged.")])
    atts = [{"data_url": "data:image/png;base64,CLEANONLY",
             "annotated_url": "data:image/png;base64,MARKEDONLY",
             "annotations": [{"type": "circle", "x": 0.8, "y": 0.1, "text": "make this red"}]}]
    spec = asyncio.run(interpret_annotations(fc, "gemini-x", "gemini", atts, "build a page"))
    assert spec and "red" in spec.lower()
    dump = json.dumps(fc._completions.calls[0]["messages"][1]["content"])
    assert "MARKEDONLY" in dump and "CLEANONLY" not in dump  # interpreter sees the marks


def test_codegen_anthropic_attachment_image_block(monkeypatch):
    fc = _patch_anthropic(monkeypatch, [
        _aresp([_ablk_tool("t1", "finish", {"summary": "done"})], "tool_use"),
    ])
    atts = [{"kind": "image", "media_type": "image/jpeg",
             "data_url": "data:image/jpeg;base64,BBBB", "annotations": []}]
    out = asyncio.run(svc.codegen_agent.run("sb1", "build", attachments=atts))
    assert out.ok is True
    content = fc.messages.calls[0]["messages"][0]["content"]
    assert isinstance(content, list)
    assert content[0]["type"] == "image" and content[0]["source"]["data"] == "BBBB"
    assert content[-1]["type"] == "text"  # text block LAST (rolling-cache tag)


def test_codegen_no_attachment_keeps_string_content(monkeypatch):
    fc = _FakeClient([_resp(tool_calls=[_tc("1", "finish", {"summary": "done"})])])
    monkeypatch.setattr(svc, "_select_model", lambda intent: (fc, "gemini-x", "gemini"))
    asyncio.run(svc.codegen_agent.run("sb1", "build"))
    assert isinstance(fc._completions.calls[0]["messages"][1]["content"], str)


if __name__ == "__main__":
    import pytest
    raise SystemExit(pytest.main([__file__, "-q"]))
