from __future__ import annotations

from unittest.mock import Mock

import requests

from core.ai_providers import test_connection as check_connection


def _response(status, payload=None):
    response = Mock(status_code=status)
    response.json.return_value = payload
    return response


def test_connection_success(monkeypatch):
    post = Mock(return_value=_response(200))
    monkeypatch.setattr("core.ai_providers.requests.post", post)

    assert check_connection("deepseek", "sk-" + "x" * 20, "deepseek-chat") == (True, "连接成功")
    post.assert_called_once()
    assert post.call_args.kwargs["timeout"] == 15


def test_connection_rejects_unknown_model_without_network(monkeypatch):
    post = Mock()
    monkeypatch.setattr("core.ai_providers.requests.post", post)

    assert check_connection("deepseek", "sk-" + "x" * 20, "gpt-4o") == (
        False, "该厂商不支持所选模型"
    )
    post.assert_not_called()


def test_connection_handles_auth_and_provider_errors(monkeypatch):
    monkeypatch.setattr("core.ai_providers.requests.post", Mock(return_value=_response(401)))
    assert check_connection("deepseek", "sk-" + "x" * 20, "deepseek-chat") == (
        False, "API Key 无效"
    )

    monkeypatch.setattr(
        "core.ai_providers.requests.post",
        Mock(return_value=_response(404, {"error": {"message": "model missing"}})),
    )
    assert check_connection("deepseek", "sk-" + "x" * 20, "deepseek-chat") == (
        False, "模型不存在: model missing"
    )


def test_connection_handles_timeout_and_plain_text(monkeypatch):
    monkeypatch.setattr(
        "core.ai_providers.requests.post",
        Mock(side_effect=requests.exceptions.Timeout()),
    )
    assert check_connection("deepseek", "sk-" + "x" * 20, "deepseek-chat") == (
        False, "连接超时"
    )

    plain = _response(500)
    plain.json.side_effect = ValueError("not json")
    monkeypatch.setattr("core.ai_providers.requests.post", Mock(return_value=plain))
    assert check_connection("deepseek", "sk-" + "x" * 20, "deepseek-chat") == (
        False, "请求失败: 500"
    )


def test_connection_rejects_empty_key(monkeypatch):
    post = Mock()
    monkeypatch.setattr("core.ai_providers.requests.post", post)
    assert check_connection("deepseek", "  ", "deepseek-chat") == (False, "API Key 为空")
    post.assert_not_called()
