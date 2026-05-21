# backend/test_asr.py
import numpy as np
import pytest
from asr import AsrEngine

def test_asr_engine_initialization():
    # Load 'tiny' model for fast test execution
    engine = AsrEngine(model_size="tiny")
    assert engine.device in ["cuda", "cpu"]
    assert engine.compute_type in ["float16", "int8"]

def test_asr_transcribe_empty():
    engine = AsrEngine(model_size="tiny")
    # 1 second of silent 16kHz audio
    audio = np.zeros(16000, dtype=np.float32)
    text, lang = engine.transcribe(audio)
    # Silence should return empty text
    assert isinstance(text, str)
    assert text == ""
