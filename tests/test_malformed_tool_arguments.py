"""A native tool call whose arguments are not valid JSON never stays in the history.

Observed with ``claude-haiku-5-5`` through OpenCode Go (an OpenAI-compatible
endpoint in front of Anthropic): the model wrote a whole document as one
``create_docx_file`` argument, the completion stopped at the output-token limit
(``finish_reason == "length"``), and the call arrived holding only the key/value
pairs finished before the cut -- ``{"path": "...", "title": "..."`` with no
closing brace. The loop executed it (a JSON error), recorded the call verbatim,
and the endpoint then refused every later request of that chat with
``messages[48].tool_calls.<id>.arguments: function arguments must contain valid
JSON``. Both behaviours were reproduced against the live endpoint.

Now the call is not run and does not enter the history as a native call; the
model is told why, and when the cause is the token limit, that it has to split
the work. Histories saved before the fix are repaired before each request.
"""
import asyncio
import json
from types import SimpleNamespace

import litellm
import pytest

from agenticblocks.blocks.llm.agent import AgentInput, LLMAgentBlock
from agenticblocks.blocks.llm.memgpt_agent import MemGPTAgentBlock
from agenticblocks.core.function_block import as_tool
from agenticblocks.utils.tool_calls import tool_arguments_json_error
from opalabotcli.litellm_compat import sanitize_agent_state, sanitize_tool_call_messages

CUT_ARGUMENTS = '{"path": "out.docx", "title": "The History of Rivers"'

executed: list[str] = []


@as_tool
def create_docx_file(path: str, title: str, content: str) -> str:
    """Create a Word document."""
    executed.append(path)
    return "created"


@as_tool
def lookup(term: str) -> str:
    """Look a term up."""
    executed.append(term)
    return f"{term}: found"


@pytest.fixture(autouse=True)
def _reset_executed():
    executed.clear()


def _call(call_id, name, arguments):
    return SimpleNamespace(id=call_id, type="function",
                           function=SimpleNamespace(name=name, arguments=arguments))


def _response(content="", tool_calls=None, finish_reason="stop"):
    message = SimpleNamespace(content=content, tool_calls=tool_calls, reasoning_content=None)
    return SimpleNamespace(choices=[SimpleNamespace(message=message, finish_reason=finish_reason)],
                           usage=None)


def _script(agent, scripted):
    """Replay *scripted* (last entry repeats); return the messages of every request."""
    sent = []

    async def fake_acompletion(messages, **_kw):
        sent.append([dict(m) for m in messages])
        return scripted[min(len(sent) - 1, len(scripted) - 1)]

    agent._acompletion = fake_acompletion
    return sent


def _replayed_arguments(messages):
    return [tc["function"]["arguments"]
            for m in messages for tc in (m.get("tool_calls") or [])]


def _all_valid_json(messages):
    return all(tool_arguments_json_error(a) is None for a in _replayed_arguments(messages))


# ---------------------------------------------------------------------------
# The helper
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("arguments", [CUT_ARGUMENTS, '{"a": 1}{', "not json"])
def test_text_that_does_not_decode_is_reported(arguments):
    assert tool_arguments_json_error(arguments)


@pytest.mark.parametrize("arguments", ['{"a": 1}', "{}", "", "   ", None, {"a": 1}])
def test_valid_json_empty_text_and_dicts_are_left_to_the_tool(arguments):
    assert tool_arguments_json_error(arguments) is None


# ---------------------------------------------------------------------------
# MemGPTAgentBlock
# ---------------------------------------------------------------------------

def _memgpt(scripted, **kwargs):
    kwargs.setdefault("max_heartbeats", 5)
    agent = MemGPTAgentBlock(name="chat_orchestrator", model="fake/model",
                             tools=[create_docx_file, lookup], **kwargs)
    return agent, _script(agent, scripted)


def test_memgpt_does_not_run_or_record_a_call_cut_at_the_token_limit():
    agent, sent = _memgpt([
        _response("Writing the file.", [_call("c1", "create_docx_file", CUT_ARGUMENTS)],
                  finish_reason="length"),
        _response("Done in sections."),
    ])

    out = asyncio.run(agent.run(AgentInput(prompt="write it")))

    assert executed == []
    assert out.response.endswith("Done in sections.")
    assert _all_valid_json(sent[1])
    assert _all_valid_json(agent.internal_history)
    alert = sent[1][-1]
    assert alert["role"] == "system"
    assert "create_docx_file" in alert["content"]
    assert "output-token limit" in alert["content"]
    # The narration beside the refused call is kept as plain assistant text.
    assert {"role": "assistant", "content": "Writing the file."} in sent[1]


def test_memgpt_without_the_token_limit_reports_the_json_error():
    agent, sent = _memgpt([
        _response("", [_call("c1", "lookup", '{"term": "x"')]),
        _response("ok"),
    ])

    asyncio.run(agent.run(AgentInput(prompt="q")))

    assert executed == []
    assert "not valid JSON" in sent[1][-1]["content"]
    assert "output-token limit" not in sent[1][-1]["content"]
    # An empty assistant turn is not recorded for a refused call.
    assert not any(m["role"] == "assistant" and not m.get("content") for m in sent[1])


def test_memgpt_runs_the_valid_calls_of_a_batch_and_reports_the_malformed_one_after_them():
    agent, sent = _memgpt([
        _response("", [_call("c1", "lookup", '{"term": "x"}'),
                       _call("c2", "create_docx_file", CUT_ARGUMENTS)],
                  finish_reason="length"),
        _response("ok"),
    ])

    asyncio.run(agent.run(AgentInput(prompt="q")))

    assert executed == ["x"]
    tail = sent[1][-3:]
    assert [tc["id"] for tc in tail[0]["tool_calls"]] == ["c1"]
    assert tail[1]["role"] == "tool" and tail[1]["tool_call_id"] == "c1"
    assert tail[2]["role"] == "system" and "create_docx_file" in tail[2]["content"]


def test_memgpt_reports_the_refused_call_to_the_tool_hooks():
    events = []
    agent, _ = _memgpt(
        [_response("", [_call("c1", "lookup", '{"term"')]), _response("ok")],
        on_tool_end=lambda event: events.append(event),
    )

    asyncio.run(agent.run(AgentInput(prompt="q")))

    assert [(e.call_id, e.ok) for e in events] == [("c1", False)]
    assert "not valid JSON" in events[0].error


def test_memgpt_repeated_malformed_calls_are_bounded_by_the_heartbeats():
    agent, sent = _memgpt(
        [_response("", [_call("c1", "lookup", '{"term"')], finish_reason="length")],
        max_heartbeats=3,
    )

    asyncio.run(agent.run(AgentInput(prompt="q")))

    assert executed == []
    assert len(sent) <= 5


def test_memgpt_accepts_a_litellm_message_object():
    """The refused call is removed from LiteLLM's own Message, not only a stub."""
    real = litellm.ModelResponse(choices=[{
        "finish_reason": "length",
        "message": {"role": "assistant", "content": "", "tool_calls": [
            {"id": "c1", "type": "function",
             "function": {"name": "create_docx_file", "arguments": CUT_ARGUMENTS}},
        ]},
    }])
    agent, sent = _memgpt([real, _response("ok")])

    asyncio.run(agent.run(AgentInput(prompt="q")))

    assert executed == []
    assert _all_valid_json(sent[1])
    assert "output-token limit" in sent[1][-1]["content"]


# ---------------------------------------------------------------------------
# LLMAgentBlock
# ---------------------------------------------------------------------------

def _llm(scripted, **kwargs):
    agent = LLMAgentBlock(name="t", model="fake/model", system_prompt="s",
                          tools=[create_docx_file, lookup], **kwargs)
    return agent, _script(agent, scripted)


def test_llm_agent_does_not_run_or_record_a_call_cut_at_the_token_limit():
    agent, sent = _llm([
        _response("", [_call("c1", "create_docx_file", CUT_ARGUMENTS)], finish_reason="length"),
        _response("Done in sections."),
    ])

    out = asyncio.run(agent.run(AgentInput(prompt="write it")))

    assert executed == []
    assert out.final_text == "Done in sections."
    assert _all_valid_json(sent[1])
    assert sent[1][-1]["role"] == "system"
    assert "output-token limit" in sent[1][-1]["content"]
    assert [(r.tool, r.ok) for r in out.tool_calls] == [("create_docx_file", False)]


def test_llm_agent_runs_the_valid_calls_of_a_batch_and_reports_the_malformed_one_after_them():
    agent, sent = _llm([
        _response("", [_call("c1", "lookup", '{"term": "x"}'),
                       _call("c2", "create_docx_file", CUT_ARGUMENTS)]),
        _response("ok"),
    ])

    asyncio.run(agent.run(AgentInput(prompt="q")))

    assert executed == ["x"]
    tail = sent[1][-3:]
    assert [tc["id"] for tc in tail[0]["tool_calls"]] == ["c1"]
    assert tail[1]["role"] == "tool"
    assert tail[2]["role"] == "system" and "create_docx_file" in tail[2]["content"]


def test_llm_agent_repeated_malformed_calls_are_bounded_by_max_tool_calls():
    agent, sent = _llm(
        [_response("", [_call("c1", "lookup", '{"term"')], finish_reason="length")],
        max_tool_calls=3,
    )

    out = asyncio.run(agent.run(AgentInput(prompt="q")))

    assert executed == []
    assert out.budget_exhausted is True
    assert len(sent) == 4  # three refused calls, then the forced final request


# ---------------------------------------------------------------------------
# Histories saved before the fix
# ---------------------------------------------------------------------------

def _saved_history(arguments=CUT_ARGUMENTS, extra_calls=()):
    calls = [{"id": "toolu_1", "type": "function",
              "function": {"name": "create_docx_file", "arguments": arguments}}]
    calls += [{"id": cid, "type": "function", "function": {"name": "lookup", "arguments": args}}
              for cid, args in extra_calls]
    history = [
        {"role": "user", "content": "write it"},
        {"role": "assistant", "content": "Writing the file.", "tool_calls": calls},
        {"role": "tool", "tool_call_id": "toolu_1", "name": "create_docx_file",
         "content": json.dumps({"error": "Expecting ',' delimiter"})},
    ]
    history += [{"role": "tool", "tool_call_id": cid, "name": "lookup", "content": "found"}
                for cid, _ in extra_calls]
    return history + [{"role": "user", "content": "try again"}]


def test_a_saved_malformed_call_becomes_text_and_its_result_a_system_note():
    cleaned = sanitize_tool_call_messages(_saved_history())

    assert _all_valid_json(cleaned)
    assert [m["role"] for m in cleaned] == ["user", "assistant", "system", "user"]
    assert "tool_calls" not in cleaned[1]
    assert cleaned[1]["content"].startswith("Writing the file.")
    assert "invalid JSON arguments" in cleaned[1]["content"]
    assert "create_docx_file" in cleaned[1]["content"]


def test_the_valid_calls_saved_beside_a_malformed_one_stay_native():
    cleaned = sanitize_tool_call_messages(_saved_history(extra_calls=[("call_2", '{"term": "x"}')]))

    assert _all_valid_json(cleaned)
    assistant = cleaned[1]
    assert [tc["id"] for tc in assistant["tool_calls"]] == ["call_2"]
    assert cleaned[2] == {"role": "tool", "tool_call_id": "call_2", "name": "lookup",
                          "content": "found"}
    assert cleaned[3]["role"] == "system" and "create_docx_file" in cleaned[3]["content"]


def test_a_long_malformed_argument_is_shortened_in_the_note():
    long_args = '{"content": "' + "x" * 5000
    cleaned = sanitize_tool_call_messages(_saved_history(arguments=long_args))

    assert len(cleaned[1]["content"]) < 1500
    assert f"{len(long_args)} characters in all" in cleaned[1]["content"]


def test_the_persisted_agent_history_is_repaired_in_place():
    agent = SimpleNamespace(internal_history=_saved_history())

    sanitize_agent_state(agent)

    assert _all_valid_json(agent.internal_history)


def test_a_well_formed_history_is_unchanged():
    history = _saved_history(arguments='{"path": "a", "title": "b", "content": "c"}')

    assert sanitize_tool_call_messages(history) == history
