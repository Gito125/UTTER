"""Silero VAD pause-based audio chunking shared by benchmark harness and worker."""

from __future__ import annotations

from dataclasses import dataclass

from utter_engine.adapters.base import AudioArray


@dataclass(slots=True)
class AudioChunk:
    """Single speech segment extracted by VAD."""

    start_sample: int
    end_sample: int
    audio: AudioArray
    sample_rate: int = 16000

    @property
    def duration_s(self) -> float:
        return len(self.audio) / float(self.sample_rate) if self.sample_rate > 0 else 0.0


def split_speech_chunks(
    audio: AudioArray,
    *,
    sample_rate: int = 16000,
    threshold: float = 0.5,
    min_speech_ms: int = 250,
    min_silence_ms: int = 600,
    max_speech_s: float = 25.0,
    speech_pad_ms: int = 250,
) -> list[AudioChunk]:
    """Split float32 mono PCM audio into pause-delimited speech chunks using Silero VAD."""
    if len(audio) == 0:
        return []

    from faster_whisper.vad import VadOptions, get_speech_timestamps

    opts = VadOptions(
        threshold=threshold,
        min_speech_duration_ms=min_speech_ms,
        min_silence_duration_ms=min_silence_ms,
        max_speech_duration_s=max_speech_s,
        speech_pad_ms=speech_pad_ms,
    )
    segments = get_speech_timestamps(audio, vad_options=opts, sampling_rate=sample_rate)

    chunks: list[AudioChunk] = []
    for seg in segments:
        start = max(0, int(seg["start"]))
        end = min(len(audio), int(seg["end"]))
        if end > start:
            chunks.append(
                AudioChunk(
                    start_sample=start,
                    end_sample=end,
                    audio=audio[start:end].copy(),
                    sample_rate=sample_rate,
                )
            )
    return chunks
