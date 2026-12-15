import asyncio

import pytest
from fastapi import Request

from app.request_body import InvalidChatBody, read_bounded_body


def make_request(chunks, content_lengths=(), *, chunked=False, disconnect=False):
    reads = []
    remaining = iter(chunks)

    async def receive():
        reads.append(True)
        chunk = next(remaining, None)
        if chunk is None:
            if disconnect:
                return {"type": "http.disconnect"}
            return {"type": "http.request", "body": b"", "more_body": False}
        return {"type": "http.request", "body": chunk, "more_body": True}

    headers = [(b"content-length", value) for value in content_lengths]
    if chunked:
        headers.append((b"transfer-encoding", b"chunked"))
    request = Request(
        {
            "type": "http",
            "headers": headers,
        },
        receive,
    )
    return request, reads


@pytest.mark.parametrize("headers", [(), (b"8",), (b"0008",)])
def test_bounded_stream_accepts_exact_limit_with_optional_length(headers):
    request, _ = make_request((b"abcd", b"efgh"), headers)
    assert asyncio.run(read_bounded_body(request, max_bytes=8)) == b"abcdefgh"


@pytest.mark.parametrize(
    "headers",
    [
        (b"",),
        (b"-1",),
        (b" 8",),
        (b"8,8",),
        (b"8", b"8"),
        (b"9",),
        (b"9" * 5000,),
    ],
)
def test_invalid_or_oversized_declared_length_is_rejected_before_body_read(headers):
    request, reads = make_request((b"abcdef",), headers)
    with pytest.raises(InvalidChatBody):
        asyncio.run(read_bounded_body(request, max_bytes=8))
    assert reads == []


def test_chunked_body_cannot_also_declare_a_length():
    request, reads = make_request((b"abcdefgh",), (b"8",), chunked=True)
    with pytest.raises(InvalidChatBody):
        asyncio.run(read_bounded_body(request, max_bytes=8))
    assert reads == []

    request, _ = make_request((b"abcdefgh",), chunked=True)
    assert asyncio.run(read_bounded_body(request, max_bytes=8)) == b"abcdefgh"


@pytest.mark.parametrize(
    "headers, reads_expected", [((), 2), ((b"2",), 1), ((b"8",), 2)]
)
def test_underreported_or_oversized_stream_stops_on_first_excess_chunk(
    headers, reads_expected
):
    request, reads = make_request((b"abcd", b"efghi", b"unread"), headers)
    with pytest.raises(InvalidChatBody):
        asyncio.run(read_bounded_body(request, max_bytes=8))
    assert len(reads) == reads_expected


def test_overreported_content_length_is_rejected_at_end_of_stream():
    request, _ = make_request((b"abcd",), (b"5",))
    with pytest.raises(InvalidChatBody):
        asyncio.run(read_bounded_body(request, max_bytes=8))


def test_disconnect_cannot_return_a_partial_body():
    request, _ = make_request((b"abcd",), disconnect=True)
    with pytest.raises(InvalidChatBody):
        asyncio.run(read_bounded_body(request, max_bytes=8))
