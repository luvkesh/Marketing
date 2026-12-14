import io
import itertools
import json
import math

import boto3
import pytest
from botocore.response import StreamingBody
from botocore.stub import Stubber
from pydantic import ValidationError

from mos.core.config import Settings
from mos.knowledge import sniff
from mos.knowledge.chunking import MAX_CHARS, OVERLAP_CHARS, chunk_segments
from mos.knowledge.embeddings import (
    DIMENSIONS,
    BedrockCohereEmbedder,
    EmbeddingError,
    LocalHashingEmbedder,
)
from mos.knowledge.extract import ExtractError, Segment, extract, run
from tests.sample_files import make_docx, make_pdf

# --- extraction (runs the real sandboxed child process) ---------------------------------


async def test_pdf_pages_are_extracted() -> None:
    result = await extract(make_pdf(["Goa beach holidays", "Kerala backwaters"]), sniff.PDF)
    assert [(s.page, s.text.strip()) for s in result.segments] == [
        (1, "Goa beach holidays"),
        (2, "Kerala backwaters"),
    ]
    assert result.truncated is False


async def test_docx_html_and_text() -> None:
    docx = await extract(make_docx(["Refund policy", "Refunds within 7 days"]), sniff.DOCX)
    assert docx.segments[0].text == "Refund policy\n\nRefunds within 7 days"
    page = b"<html><head><title>About</title><script>steal()</script></head>"
    page += b"<body><p>We fly</p><style>p{}</style><p>to 90 countries</p></body></html>"
    html = await extract(page, sniff.HTML)
    text = html.segments[0].text
    assert html.title == "About"
    assert docx.title is None
    assert text.startswith("About\n\n")
    assert "We fly" in text
    assert "to 90 countries" in text
    assert "steal" not in text
    assert "p{}" not in text
    hindi = await extract("यात्रा\r\nबुक".encode(), sniff.TEXT)
    assert hindi.segments[0].text == "यात्रा\nबुक"


@pytest.mark.parametrize(
    ("data", "mime", "code"),
    [
        (b"%PDF-1.4 not really a pdf", sniff.PDF, "corrupt_pdf"),
        (b"PK\x03\x04broken", sniff.DOCX, "parse_error"),
        (b"x", "application/x-msdownload", "unsupported_type"),
    ],
)
async def test_bad_input_is_a_parse_error_not_a_crash(data: bytes, mime: str, code: str) -> None:
    with pytest.raises(ExtractError) as err:
        await extract(data, mime)
    assert err.value.code == code


async def test_wall_clock_timeout_kills_the_child() -> None:
    with pytest.raises(ExtractError, match="extract_timeout"):
        await extract(b"x" * 10, sniff.TEXT, timeout_seconds=0.001)


def test_text_budget_truncates(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("mos.knowledge.extract.MAX_CHARS", 10)
    result = run(sniff.TEXT, b"0123456789abcdef")
    assert result == {
        "ok": True,
        "segments": [{"text": "0123456789", "page": None}],
        "truncated": True,
        "title": None,
    }


# --- chunking ---------------------------------------------------------------------------


def _words(text: str) -> list[str]:
    return text.split()


def test_chunks_are_bounded_ordered_and_lose_nothing() -> None:
    paragraphs = [" ".join(f"w{p}x{i}" for i in range(60)) for p in range(30)]
    segments = [Segment("\n\n".join(paragraphs[:15]), 1), Segment("\n\n".join(paragraphs[15:]), 2)]
    chunks = chunk_segments(segments)
    assert len(chunks) > 5
    assert [c.ordinal for c in chunks] == list(range(len(chunks)))
    assert all(len(c.text) <= MAX_CHARS + OVERLAP_CHARS for c in chunks)
    covered = {w for c in chunks for w in _words(c.text)}
    assert covered == {w for p in paragraphs for w in _words(p)}
    assert chunks[0].page_start == 1
    assert chunks[-1].page_end == 2
    # consecutive chunks overlap so a sentence cut at a boundary stays findable
    for a, b in itertools.pairwise(chunks):
        assert _words(b.text)[0] in _words(a.text)


def test_long_sentences_and_hindi_danda_split() -> None:
    hindi = "यह एक वाक्य है। " * 200
    chunks = chunk_segments([Segment(hindi)])
    assert all(len(c.text) <= MAX_CHARS + OVERLAP_CHARS for c in chunks)
    unbroken = "a" * 5000
    chunks = chunk_segments([Segment(unbroken)])
    assert "".join(c.text.replace(" ", "") for c in chunks).count("a") >= 5000


def test_empty_text_gives_no_chunks() -> None:
    assert chunk_segments([Segment("   \n\n  "), Segment("")]) == []


# --- embeddings -------------------------------------------------------------------------


def _cos(a: list[float], b: list[float]) -> float:
    return sum(x * y for x, y in zip(a, b, strict=True))


async def test_local_hashing_embedder_is_lexical_and_normalized() -> None:
    e = LocalHashingEmbedder()
    a, b, c = await e.embed_documents(
        ["cheap flights to Goa", "Goa flights cheap deals", "hotel loyalty programme"]
    )
    assert len(a) == DIMENSIONS
    assert math.isclose(math.sqrt(sum(x * x for x in a)), 1.0, rel_tol=1e-9)
    assert _cos(a, b) > 0.4 > _cos(a, c)
    assert await e.embed_query("cheap flights to Goa") == a


def _bedrock() -> tuple[BedrockCohereEmbedder, Stubber]:
    client = boto3.client(
        "bedrock-runtime",
        region_name="ap-south-1",
        aws_access_key_id="test",
        aws_secret_access_key="test",  # noqa: S106 - stubbed client, no network
    )
    return BedrockCohereEmbedder(client), Stubber(client)


def _response(n: int) -> dict[str, object]:
    body = json.dumps({"embeddings": [[0.5] * DIMENSIONS] * n, "id": "x"}).encode()
    return {
        "body": StreamingBody(io.BytesIO(body), len(body)),
        "contentType": "application/json",
    }


async def test_bedrock_request_shape_and_batching() -> None:
    embedder, stub = _bedrock()
    texts = [f"text {i}" for i in range(100)] + ["y" * 5000]
    for batch in (texts[:96], texts[96:]):
        stub.add_response(
            "invoke_model",
            _response(len(batch)),
            {
                "modelId": "cohere.embed-multilingual-v3",
                "body": json.dumps(
                    {
                        "texts": [t[:2048] for t in batch],
                        "input_type": "search_document",
                        "truncate": "END",
                    }
                ),
                "contentType": "application/json",
                "accept": "application/json",
            },
        )
    with stub:
        vectors = await embedder.embed_documents(texts)
    assert len(vectors) == 101
    assert embedder.model == "bedrock:cohere.embed-multilingual-v3"
    stub.assert_no_pending_responses()


async def test_bedrock_query_uses_search_query_input_type() -> None:
    embedder, stub = _bedrock()
    stub.add_response(
        "invoke_model",
        _response(1),
        {
            "modelId": "cohere.embed-multilingual-v3",
            "body": json.dumps({"texts": ["goa"], "input_type": "search_query", "truncate": "END"}),
            "contentType": "application/json",
            "accept": "application/json",
        },
    )
    with stub:
        assert len(await embedder.embed_query("goa")) == DIMENSIONS


async def test_bedrock_errors_become_embedding_errors() -> None:
    embedder, stub = _bedrock()
    stub.add_client_error("invoke_model", "ThrottlingException")
    stub.add_response("invoke_model", _response(2))  # wrong count for one text
    with stub:
        with pytest.raises(EmbeddingError):
            await embedder.embed_documents(["a"])
        with pytest.raises(EmbeddingError, match="shape"):
            await embedder.embed_documents(["a"])


@pytest.mark.parametrize("environment", ["staging", "production"])
def test_hosted_environments_refuse_the_hashing_embedder(environment: str) -> None:
    with pytest.raises(ValidationError, match="local and CI only"):
        Settings(environment=environment, av_scanner="clamd")
