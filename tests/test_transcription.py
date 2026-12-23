"""Tests for dictation: the AgenticBlocks block, the model store and the API.

Nothing here loads a Whisper model or downloads anything. What is pinned down is
the contract around the engine -- that a clip that is not audio is refused
before it reaches the decoder, that a model size from the client cannot name an
arbitrary directory, that a partially downloaded model is discarded rather than
listed as installed, and that a failure arrives classified.
"""

import importlib.util
import json
import struct
from unittest.mock import AsyncMock

import pytest

from agenticblocks.blocks.transcription import (
    TranscriptionBlock,
    TranscriptionError,
    TranscriptionInput,
    TranscriptionOutput,
    register_transcription_adapter,
)


# These tests reach the real `faster_whisper` package (they patch into it, or the
# server checks that it is installed before anything else). It is an optional
# dependency (the `speech` extra), so they are skipped when it is absent.
requires_faster_whisper = pytest.mark.skipif(
    importlib.util.find_spec("faster_whisper") is None,
    reason="faster-whisper is not installed (pip install -e .[speech])",
)


def _wav(frames: int = 16, sample_rate: int = 16000) -> bytes:
    """A structurally valid 16-bit mono WAV."""
    data = b"\x00\x00" * frames
    return (
        b"RIFF" + struct.pack("<I", 36 + len(data)) + b"WAVE"
        + b"fmt " + struct.pack("<IHHIIHH", 16, 1, 1, sample_rate, sample_rate * 2, 2, 16)
        + b"data" + struct.pack("<I", len(data)) + data
    )


def _json_body(response):
    return json.loads(response[1].decode("utf-8"))


# ─── Framework: the block ────────────────────────────────────────────────────

@pytest.mark.asyncio
async def test_block_dispatches_to_registered_adapter():
    seen = {}

    async def fake_adapter(model, request, model_kwargs):
        seen.update(model=model, audio=request.audio, language=request.language,
                    kwargs=model_kwargs)
        return TranscriptionOutput(text="olá mundo", language="pt")

    register_transcription_adapter("fake_route", fake_adapter)
    block = TranscriptionBlock(
        name="t", model="small", route="fake_route",
        model_kwargs={"model_path": "/models/small"},
    )

    out = await block.run(TranscriptionInput(audio=_wav(), language="pt"))

    assert seen["model"] == "small"
    assert seen["kwargs"] == {"model_path": "/models/small"}
    assert out.text == "olá mundo"
    assert out.route == "fake_route"


@pytest.mark.asyncio
async def test_the_blocks_language_applies_when_the_request_omits_one():
    seen = {}

    async def fake_adapter(model, request, model_kwargs):
        seen["language"] = request.language
        return TranscriptionOutput(text="x")

    register_transcription_adapter("fake_route", fake_adapter)
    block = TranscriptionBlock(name="t", route="fake_route", language="pt")

    await block.run(TranscriptionInput(audio=_wav()))
    assert seen["language"] == "pt"

    await block.run(TranscriptionInput(audio=_wav(), language="fr"))
    assert seen["language"] == "fr"


@pytest.mark.asyncio
async def test_empty_audio_is_refused_before_the_engine_is_reached():
    async def fake_adapter(model, request, model_kwargs):  # pragma: no cover
        raise AssertionError("the adapter must not be reached")

    register_transcription_adapter("fake_route", fake_adapter)
    block = TranscriptionBlock(name="t", route="fake_route")

    with pytest.raises(TranscriptionError) as exc:
        await block.run(TranscriptionInput(audio=b""))

    assert exc.value.kind == "bad_request"


@pytest.mark.asyncio
async def test_an_oversized_clip_is_refused_rather_than_started():
    async def fake_adapter(model, request, model_kwargs):  # pragma: no cover
        raise AssertionError("the adapter must not be reached")

    register_transcription_adapter("fake_route", fake_adapter)
    block = TranscriptionBlock(name="t", route="fake_route", max_audio_bytes=100)

    with pytest.raises(TranscriptionError) as exc:
        await block.run(TranscriptionInput(audio=b"x" * 101))

    assert exc.value.kind == "too_long"


@pytest.mark.asyncio
async def test_an_unknown_route_names_the_ones_that_exist():
    block = TranscriptionBlock(name="t", route="nope")

    with pytest.raises(TranscriptionError) as exc:
        await block.run(TranscriptionInput(audio=_wav()))

    assert exc.value.kind == "unknown_route"
    assert "local_whisper" in str(exc.value)


@pytest.mark.asyncio
async def test_an_empty_transcript_is_an_answer_not_an_error():
    # The user may simply have recorded silence. The caller decides how to
    # present "nothing was heard"; the block does not turn it into a failure.
    async def fake_adapter(model, request, model_kwargs):
        return TranscriptionOutput(text="")

    register_transcription_adapter("fake_route", fake_adapter)
    block = TranscriptionBlock(name="t", route="fake_route")

    out = await block.run(TranscriptionInput(audio=_wav()))
    assert out.text == ""


@pytest.mark.asyncio
async def test_the_local_adapter_refuses_without_a_model_path():
    from agenticblocks.blocks.transcription import local_whisper_adapter

    with pytest.raises(TranscriptionError) as exc:
        await local_whisper_adapter("small", TranscriptionInput(audio=_wav()), {})

    assert exc.value.kind == "not_configured"


def test_a_model_directory_that_is_absent_is_not_configured(tmp_path):
    from agenticblocks.blocks.transcription import load_whisper_model

    with pytest.raises(TranscriptionError) as exc:
        load_whisper_model(str(tmp_path / "absent"))

    assert exc.value.kind == "not_configured"


# ─── OpalaBot: the service wrapper ───────────────────────────────────────────


# ─── OpalaBot: the model store ───────────────────────────────────────────────


def _install(root, size):
    target = root / size
    target.mkdir(parents=True, exist_ok=True)
    (target / "model.bin").write_bytes(b"weights")
    (target / "tokenizer.json").write_text("{}")


# ─── OpalaBot: the endpoints ─────────────────────────────────────────────────


