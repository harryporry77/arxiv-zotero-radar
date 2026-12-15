import io
import json

import pytest

from paper_radar import affiliations
from paper_radar.config import AffiliationConfig
from paper_radar.models import Author, Paper
from paper_radar.scoring import ScoringConfig


def paper():
    return Paper(
        "arxiv",
        "2401.12345v1",
        "Example Paper",
        authors=[Author("Yifan Cheng"), Author("Shijia Liao"), Author("Jiahua Liu")],
        url="https://arxiv.org/abs/2401.12345v1",
        arxiv_id="2401.12345",
        doi="10.1234/example",
        pdf_url="https://arxiv.org/pdf/2401.12345v1",
    )


def test_summary_counts_distinct_institutions_and_unknown_authors():
    value = paper()
    value.authors = [
        Author("A", "Example University; Example Lab"),
        Author("B", "Example University"),
        Author("C"),
    ]
    assert affiliations.affiliation_summary(value) == {
        "institutions": [
            {"name": "Example University", "author_count": 2},
            {"name": "Example Lab", "author_count": 1},
        ],
        "unmatched_authors": 1,
        "total_authors": 3,
        "matched_authors": 2,
    }


class Reader:
    def __init__(self, text):
        self.text = text
        self.is_encrypted = False
        self.pages = [self]

    def extract_text(self):
        return self.text


@pytest.mark.parametrize(
    "bad",
    [
        {"authors": [{"name": "wrong", "affiliation": "Example University"}]},
        {"authors": [{"name": "Yifan Cheng", "affiliation": "Example University"}]},
        {
            "authors": [
                {"name": "Yifan Cheng", "affiliation": "Example University"},
                {"name": "Shijia Liao", "affiliation": "Other University"},
                {"name": "Jiahua Liu", "affiliation": "Third University"},
            ],
            "extra": True,
        },
    ],
)
def test_model_must_cover_exact_author_list(monkeypatch, bad):
    import sys
    from types import SimpleNamespace

    monkeypatch.setitem(
        sys.modules, "pypdf", SimpleNamespace(PdfReader=lambda raw: Reader("Example University"))
    )
    value = paper()

    class Response:
        status = 200

        def __enter__(self):
            return self

        def __exit__(self, *args):
            pass

        def read(self, limit=-1):
            if isinstance(self, PDFResponse):
                return b"%PDF-1.4\n%%EOF"
            return json.dumps({"choices": [{"message": {"content": json.dumps(bad)}}]}).encode()

        def read1(self, limit=-1):
            return self.read(limit)

    class PDFResponse(Response):
        pass

    class Opener:
        def open(self, request, **kwargs):
            return PDFResponse() if isinstance(request, str) else Response()

    monkeypatch.setattr(affiliations, "build_opener", lambda *args: Opener())
    config = AffiliationConfig()
    with pytest.raises(ValueError):
        affiliations._extract(
            value, config, ScoringConfig(api_key="fake-key"), "https://invalid.example"
        )


def test_pdf_extraction_and_model_extraction(monkeypatch):
    import sys
    from types import SimpleNamespace

    monkeypatch.setitem(
        sys.modules,
        "pypdf",
        SimpleNamespace(
            PdfReader=lambda raw: Reader(
                "Yifan Cheng, Shijia Liao, Jiahua Liu\nExample University\nThird University",
            )
        ),
    )
    value = paper()
    result = {
        "authors": [
            {"name": "Yifan Cheng", "affiliation": "Example University"},
            {"name": "Shijia Liao", "affiliation": "Example University"},
            {"name": "Jiahua Liu", "affiliation": ""},
        ]
    }

    class Response(io.BytesIO):
        status = 200

    requests = []

    class Opener:
        def open(self, request, **kwargs):
            if request.data is None:
                return Response(b"%PDF-1.4\n%%EOF")
            requests.append(json.loads(request.data))
            return Response(
                json.dumps({"choices": [{"message": {"content": json.dumps(result)}}]}).encode()
            )

    monkeypatch.setattr(affiliations, "build_opener", lambda *args: Opener())
    affiliations._extract(
        value, AffiliationConfig(), ScoringConfig(api_key="fake-key"), "https://invalid.example"
    )
    assert requests[0]["model"] == "ecnu-max"
    assert requests[0]["messages"][0]["role"] == "system"
    assert json.loads(requests[0]["messages"][1]["content"])["authors"] == [
        "Yifan Cheng", "Shijia Liao", "Jiahua Liu",
    ]
    assert [author.affiliation for author in value.authors] == [
        "Example University",
        "Example University",
        None,
    ]
    summary = affiliations.affiliation_summary(value)
    assert summary["institutions"] == [{"name": "Example University", "author_count": 2}]
    assert summary["unmatched_authors"] == 1


def test_metadata_fallback_preserves_existing_values(monkeypatch):
    value = paper()
    value.authors[0].affiliation = "Existing University"

    def request(url, timeout):
        return json.dumps(
            {
                "results": [
                    {
                        "display_name": value.title,
                        "authorships": [
                            {
                                "author": {"display_name": author.name},
                                "institutions": [
                                    {"display_name": "Remote University"},
                                ],
                            }
                            for author in value.authors
                        ],
                    }
                ]
            }
        ).encode()

    monkeypatch.setattr(affiliations, "_request", request)
    affiliations._metadata_fallback(value, 10)
    assert value.authors[0].affiliation == "Existing University"
    assert all(author.affiliation == "Remote University" for author in value.authors[1:])


@pytest.mark.parametrize(
    "kwargs",
    [
        {"timeout": 0},
        {"max_pdf_bytes": 0},
        {"first_page_only": "yes"},
    ],
)
def test_affiliation_config_validation(kwargs):
    with pytest.raises(ValueError):
        AffiliationConfig(**kwargs)
