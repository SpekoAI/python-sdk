"""Unit tests for SSE line splitting and event framing in ``spekoai._http``."""

import json
from collections.abc import AsyncIterator, Iterable
from typing import Any

import pytest

from spekoai._http import (
    aiter_sse,
    aiter_sse_with_id,
    decode_sse_block,
    decode_sse_block_with_id,
    iter_sse,
    iter_sse_with_id,
)

# Characters ``str.splitlines()`` treats as line breaks but the SSE spec does not.
NON_SSE_BREAKS = [" ", " ", "\u0085", "\x0b", "\x0c", "\x1c", "\x1d", "\x1e"]
CONTROL_BREAKS = ["\x0b", "\x0c", "\x1c", "\x1d", "\x1e"]
# JSON allows these unescaped inside strings; ``json.loads`` rejects the control characters.
JSON_SAFE_BREAKS = [" ", " ", "\u0085"]


async def _agen(chunks: Iterable[str]) -> AsyncIterator[str]:
    for chunk in chunks:
        yield chunk


def _plain(chunks: list[str]) -> list[tuple[str, Any]]:
    return list(iter_sse(chunks))


async def _aplain(chunks: list[str]) -> list[tuple[str, Any]]:
    return [item async for item in aiter_sse(_agen(chunks))]


def _with_id(chunks: list[str]) -> list[tuple[str, Any]]:
    return [(event, data) for event, _id, data in iter_sse_with_id(chunks)]


async def _awith_id(chunks: list[str]) -> list[tuple[str, Any]]:
    return [(event, data) async for event, _id, data in aiter_sse_with_id(_agen(chunks))]


ALL_ITERATORS = [_plain, _aplain, _with_id, _awith_id]


async def _run(fn: Any, chunks: list[str]) -> list[tuple[str, Any]]:
    result = fn(chunks)
    if hasattr(result, "__await__"):
        return await result
    return result


# --- line splitting -------------------------------------------------------------------------


@pytest.mark.parametrize("sep", JSON_SAFE_BREAKS)
def test_decode_keeps_json_with_non_sse_line_separators(sep: str) -> None:
    payload = {"text": f"before{sep}after"}
    block = f"event: transcript\ndata: {json.dumps(payload, ensure_ascii=False)}"
    assert decode_sse_block(block) == ("transcript", payload)
    assert decode_sse_block_with_id(f"id: 7\n{block}") == ("transcript", "7", payload)


@pytest.mark.parametrize("sep", CONTROL_BREAKS)
def test_decode_does_not_truncate_data_at_non_sse_breaks(sep: str) -> None:
    # \x0b etc. are invalid raw in JSON, so the data falls back to the raw string; it must
    # still be the complete line, not cut at the separator.
    raw = f'{{"text": "a{sep}b"}}'
    assert decode_sse_block(f"event: x\ndata: {raw}") == ("x", raw)
    assert decode_sse_block_with_id(f"id: 1\nevent: x\ndata: {raw}") == ("x", "1", raw)


@pytest.mark.parametrize("sep", NON_SSE_BREAKS)
def test_non_sse_break_in_id_and_event_is_not_a_line_break(sep: str) -> None:
    block = f"id: a{sep}b\nevent: e{sep}f\ndata: 1"
    event, event_id, data = decode_sse_block_with_id(block)
    assert (event, event_id, data) == (f"e{sep}f", f"a{sep}b", 1)


@pytest.mark.parametrize("eol", ["\n", "\r\n", "\r"])
def test_decode_splits_lines_on_lf_crlf_and_cr(eol: str) -> None:
    block = eol.join(["id: 3", "event: tick", ": comment", 'data: {"a":', "data: 1}"])
    assert decode_sse_block_with_id(block) == ("tick", "3", {"a": 1})


def test_decode_joins_multiline_data_and_ignores_comments() -> None:
    block = ": keep-alive\nevent: m\ndata: line one\ndata: line two\n:another"
    assert decode_sse_block(block) == ("m", "line one\nline two")


# --- framing --------------------------------------------------------------------------------


@pytest.mark.parametrize("fn", ALL_ITERATORS)
@pytest.mark.parametrize("eol", ["\n", "\r\n", "\r"])
async def test_frames_split_on_each_line_ending(fn: Any, eol: str) -> None:
    stream = eol.join(["event: a", 'data: {"n": 1}', "", "event: b", 'data: {"n": 2}', "", ""])
    assert await _run(fn, [stream]) == [("a", {"n": 1}), ("b", {"n": 2})]


@pytest.mark.parametrize("fn", ALL_ITERATORS)
@pytest.mark.parametrize("eol", ["\n", "\r\n", "\r"])
async def test_frames_survive_every_chunk_boundary(fn: Any, eol: str) -> None:
    stream = eol.join(["event: a", 'data: {"n": 1}', "", "event: b", 'data: {"n": 2}', "", ""])
    expected = [("a", {"n": 1}), ("b", {"n": 2})]
    for cut in range(1, len(stream)):
        assert await _run(fn, [stream[:cut], stream[cut:]]) == expected, cut
    assert await _run(fn, list(stream)) == expected


@pytest.mark.parametrize("fn", ALL_ITERATORS)
async def test_crlf_split_between_cr_and_lf(fn: Any) -> None:
    chunks = ["event: a\r\ndata: 1\r", "\n\r", "\nevent: b\r\ndata: 2\r\n\r\n"]
    assert await _run(fn, chunks) == [("a", 1), ("b", 2)]


@pytest.mark.parametrize("fn", ALL_ITERATORS)
async def test_lone_trailing_cr_at_eof_terminates_the_frame(fn: Any) -> None:
    assert await _run(fn, ["event: a\rdata: 1\r\r"]) == [("a", 1)]
    assert await _run(fn, ["event: a\rdata: 1\r", "\r"]) == [("a", 1)]
    assert await _run(fn, ["event: a\rdata: 1\r"]) == [("a", 1)]


@pytest.mark.parametrize("fn", ALL_ITERATORS)
async def test_unterminated_final_block_is_still_flushed(fn: Any) -> None:
    assert await _run(fn, ["event: a\ndata: 1\n\nevent: b\ndata: 2"]) == [("a", 1), ("b", 2)]


@pytest.mark.parametrize("fn", ALL_ITERATORS)
async def test_blank_lines_between_frames_emit_nothing(fn: Any) -> None:
    assert await _run(fn, ["\n\n\r\n\r\n\revent: a\ndata: 1\n\n\n\n"]) == [("a", 1)]


@pytest.mark.parametrize("fn", ALL_ITERATORS)
@pytest.mark.parametrize("sep", JSON_SAFE_BREAKS)
async def test_framing_keeps_json_with_non_sse_separators(fn: Any, sep: str) -> None:
    payload = {"text": f"x{sep}y"}
    line = json.dumps(payload, ensure_ascii=False)
    stream = f"event: a\r\ndata: {line}\r\n\r\nevent: b\r\ndata: {line}\r\n\r\n"
    assert await _run(fn, [stream]) == [("a", payload), ("b", payload)]
    assert await _run(fn, [stream[:25], stream[25:]]) == [("a", payload), ("b", payload)]


@pytest.mark.parametrize("fn", ALL_ITERATORS)
@pytest.mark.parametrize("sep", CONTROL_BREAKS)
async def test_framing_keeps_raw_data_with_control_separators(fn: Any, sep: str) -> None:
    raw = f"a{sep}b"
    assert await _run(fn, [f"data: {raw}\n\ndata: z\n\n"]) == [("message", raw), ("message", "z")]


@pytest.mark.parametrize("eol", ["\n", "\r\n", "\r"])
async def test_ids_and_comments_are_tracked_per_frame(eol: str) -> None:
    stream = eol.join(
        [": hello", "id: 1", "event: a", "data: 1", "", "event: b", "data: 2", "",
         "id: 3", "data: x", "data: y", "", ""]
    )  # fmt: skip
    expected = [("a", "1", 1), ("b", None, 2), ("message", "3", "x\ny")]
    sync = list(iter_sse_with_id([stream]))
    assert sync == expected
    assert [item async for item in aiter_sse_with_id(_agen([stream]))] == expected
    assert list(iter_sse_with_id(list(stream))) == expected
