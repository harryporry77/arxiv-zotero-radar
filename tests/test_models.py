"""标题指纹的测试。以后去重全靠它，先把它钉死。"""

from paper_radar.models import Paper, normalize_title


def test_normalize_ignores_case_punctuation_and_spaces():
    a = normalize_title("Attention Is All You Need!")
    b = normalize_title("attention is all you need")
    c = normalize_title("Attention  is all-you-need")
    assert a == b == c


def test_normalize_keeps_digits():
    assert normalize_title("Speech Enhancement v2") == "speechenhancementv2"


def test_fingerprint_uses_title():
    p = Paper(source="arxiv", source_id="2611.1v1", title="A Study of X.")
    assert p.fingerprint() == "astudyofx"


def test_two_sources_same_title_collide():
    """arXiv 版和 OpenAIX 版的同一篇论文，指纹必须一致 —— 这是三层去重的第三层。"""
    a = Paper(source="arxiv", source_id="2611.1v1", title="Causal Speech Enhancement")
    b = Paper(source="openalex", source_id="W123", title="Causal speech enhancement.")
    assert a.fingerprint() == b.fingerprint()
