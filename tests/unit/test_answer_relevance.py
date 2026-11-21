"""答案是否答非所问的纯函数测试（不调模型）。"""

from scripts.eval.in_domain_judge import diagnose_answer


def sources(content: str = "ToolCallLimit 限制工具调用次数", n: int = 1) -> list[dict]:
    return [
        {
            "n": n,
            "source_name": "Agent/知识点章节/05_Agent中间件.md",
            "heading": "ToolCallLimit",
            "content": content,
        }
    ]


def test_off_topic_with_citation_fails():
    """资料没提问题对象，回答却挂角标 → FAIL（答非所问）。"""
    diag = diagnose_answer(
        "并行工具调用怎么配置",
        "并行工具调用可以这样配置 [1]",
        sources(),
    )

    assert diag["verdict"] == "FAIL"
    assert "答非所问" in diag["reason"]
    assert diag["mentions_question"] is False


def test_off_topic_general_without_citation_passes():
    """资料没写，回答声明通识且不挂角标 → PASS。"""
    diag = diagnose_answer(
        "并行工具调用怎么配置",
        "笔记里没有相关内容；一般来说可以并行发起多个工具调用。",
        sources(),
    )

    assert diag["verdict"] == "PASS"
    assert "资料没写" in diag["reason"] or "通识" in diag["reason"]
    assert diag["citations"] == []


def test_citation_out_of_range_fails():
    """引用编号不存在 / 角标越界 → FAIL。"""
    diag = diagnose_answer(
        "并行工具调用怎么配置",
        "见资料 [5]",
        sources(),
    )

    assert diag["verdict"] == "FAIL"
    assert "角标越界" in diag["reason"]
    assert diag["over"] == [5]


def test_off_topic_declared_with_citation_goes_to_llm():
    """回答已声明资料不足、只是引用相关内容时，不机械判 FAIL，交给 LLM judge。"""
    diag = diagnose_answer(
        "并行工具调用怎么配置",
        "笔记里没有这部分；资料只提到工具调用次数限制 [1]。",
        sources(),
    )

    assert diag["verdict"] is None
    assert diag["declares_general"] is True


def test_off_topic_without_citation_or_declaration_passes():
    """产品策略 B：资料没写，但回答没挂角标，允许通识回答。"""
    diag = diagnose_answer(
        "并行工具调用怎么配置",
        "一般可以并行发起多个工具调用，然后统一收集结果。",
        sources(),
    )

    assert diag["verdict"] == "PASS"
    assert diag["citations"] == []
