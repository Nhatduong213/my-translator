# backend/asr.py
import ctranslate2
from faster_whisper import WhisperModel
import sys
import numpy as np

_CUDA_SUPPORTED = None

class AsrEngine:
    def __init__(self, model_size="base"):
        global _CUDA_SUPPORTED
        self.device = "cpu"
        self.compute_type = "int8"
        
        # If CUDA is already marked as unsupported from a prior attempt, skip directly to CPU
        if _CUDA_SUPPORTED is False:
            self.model = WhisperModel(
                model_size,
                device="cpu",
                compute_type="int8"
            )
            return
            
        # If CUDA is supported or untried
        if _CUDA_SUPPORTED is True or (_CUDA_SUPPORTED is None and ctranslate2.get_cuda_device_count() > 0):
            try:
                self.model = WhisperModel(
                    model_size,
                    device="cuda",
                    compute_type="float16"
                )
                # Dry-run 10ms of silent audio to force-load CUDA dynamic DLLs
                dummy = np.zeros(160, dtype=np.float32)
                self.model.transcribe(dummy, beam_size=1)
                
                self.device = "cuda"
                self.compute_type = "float16"
                _CUDA_SUPPORTED = True
                return
            except Exception as e:
                sys.stderr.write(f"CUDA dry-run failed (falling back to CPU permanently): {str(e)}\n")
                sys.stderr.flush()
                _CUDA_SUPPORTED = False
                
        # Fallback to CPU
        self.model = WhisperModel(
            model_size,
            device="cpu",
            compute_type="int8"
        )

    def transcribe(self, audio_data, language=None):
        # language=None triggers Whisper's native auto-detect
        segments, info = self.model.transcribe(
            audio_data,
            beam_size=5,
            language=language if language != "auto" else None,
            vad_filter=True,
            vad_parameters=dict(
                threshold=0.3,
                min_speech_duration_ms=250,
                min_silence_duration_ms=500,
                speech_pad_ms=400,
            )
        )
        text = "".join([seg.text for seg in segments])
        return text.strip(), info.language

