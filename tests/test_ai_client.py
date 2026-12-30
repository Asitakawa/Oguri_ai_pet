"""AI client request assembly and side-effect safety."""
from __future__ import annotations

import threading
from unittest.mock import Mock

from core.ai_client import AIClient


def _client(post):
    client = AIClient.__new__(AIClient)
    client.api_key = "x" * 20
    client.model = "test-model"
    client.supports_vision = False
    client._url = "https://example.invalid/chat"
    client._facts = None
    client._session = Mock()
    client._system_prompt = lambda: "system"
    client._post = post
    return client


def _tool_reply(arguments='{"action":"add","title":"吃饭"}'):
    return {
        "choices": [{
            "finish_reason": "tool_calls",
            "message": {
                "role": "assistant",
                "tool_calls": [{
                    "id": "call-1",
                    "function": {"name": "schedule", "arguments": arguments},
                }],
            },
        }],
    }


def test_tool_call_is_not_repeated_after_followup_failure():
    post = Mock(side_effect=[_tool_reply(), None, _tool_reply(), None])
    execute = Mock(return_value="已添加")
    client = _client(post)

    result = client.call("安排吃饭", tools=[{}], execute_tool=execute, max_retries=2)

    assert result is None
    assert execute.call_count == 1
    assert post.call_count == 4


def test_same_tool_call_in_one_request_is_cached():
    second = {"choices": [{"message": {"content": "完成"}}]}
    post = Mock(side_effect=[_tool_reply(), _tool_reply(), second])
    execute = Mock(return_value="已完成")
    client = _client(post)

    result = client.call("安排吃饭", tools=[{}], execute_tool=execute)

    assert result == "完成"
    assert execute.call_count == 1


def test_cancelled_request_does_not_call_provider():
    post = Mock()
    client = _client(post)
    event = threading.Event()
    event.set()
    assert client.call("test", cancel_event=event) is None
    post.assert_not_called()


def test_retry_backoff_can_be_cancelled():
    event = threading.Event()
    post = Mock(side_effect=TimeoutError())
    client = _client(post)
    # The helper is intentionally isolated from requests so this stays fast.
    event.set()
    assert client._retry_wait(30, event) is True
