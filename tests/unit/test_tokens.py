"""token 计数：编码加载失败时不能把整轮打挂。"""

from deepfocus.core import tokens


def test_empty_returns_zero():
    assert tokens.count_tokens("") == 0


def test_fallback_when_encoder_unavailable(monkeypatch):
    monkeypatch.setattr(tokens, "_get_encoder", lambda: None)
    assert tokens.count_tokens("abcdefgh") == 2
    assert tokens.count_tokens("中") == 1