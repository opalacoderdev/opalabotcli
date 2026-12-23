"""Persistent project instructions reach each provider request without editing history."""
import copy
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from agenticblocks.blocks.llm.agent import LLMAgentBlock
from agenticblocks.blocks.llm.memgpt_agent import MemGPTAgentBlock
from agenticblocks.utils.messages import prepend_user_prompt


@pytest.mark.parametrize('agent_class', [LLMAgentBlock, MemGPTAgentBlock])
@pytest.mark.asyncio
async def test_each_provider_call_retains_prefix_without_mutating_history(agent_class, monkeypatch):
    provider = AsyncMock(return_value=SimpleNamespace(choices=[]))
    monkeypatch.setattr('litellm.acompletion', provider)
    agent = agent_class(name='test', model='test/model', use_shared_router=False,
                        user_prompt_prefix='  Keep citations.\nUse English.  ')
    history = [
        {'role': 'system', 'content': 'System'},
        {'role': 'user', 'content': [{'type': 'text', 'text': 'Inspect'},
                                   {'type': 'image_url', 'image_url': {'url': 'data:image/png;base64,AA=='}}]},
        {'role': 'assistant', 'content': None, 'tool_calls': [{'id': 'call1', 'type': 'function', 'function': {'name': 'read_file', 'arguments': '{}'}}]},
        {'role': 'tool', 'tool_call_id': 'call1', 'content': 'Result'},
    ]
    original = copy.deepcopy(history)
    for _ in range(2):
        await agent._acompletion(history)
        sent = provider.call_args.kwargs['messages']
        assert sent[1]['content'][0]['text'] == agent.user_prompt_prefix + '\n\n'
        assert sent[1]['content'][1:] == original[1]['content']
        assert sent[2:] == original[2:]
        assert history == original
    await agent._acompletion([{'role': 'system', 'content': 'Compacted context'}])
    assert provider.call_args.kwargs['messages'][1] == {'role': 'user', 'content': agent.user_prompt_prefix}


def test_empty_and_text_prefix():
    messages = [{'role': 'user', 'content': 'Question'}]
    assert prepend_user_prompt(messages, '') == messages
    assert prepend_user_prompt(messages, 'Rules')[0]['content'] == 'Rules\n\nQuestion'
    assert messages[0]['content'] == 'Question'


