# backend/vad.py
import os
import sys
import urllib.request
import numpy as np
import onnxruntime as ort
from collections import deque

def _get_default_model_path():
    if getattr(sys, 'frozen', False):
        # Running as PyInstaller bundle
        base = sys._MEIPASS
    else:
        base = os.path.dirname(os.path.abspath(__file__))
    return os.path.join(base, "silero_vad.onnx")

class SileroVAD:
    OFFICIAL_URL = "https://github.com/snakers4/silero-vad/raw/master/src/silero_vad/data/silero_vad.onnx"
    
    def __init__(self, model_path=None):
        if model_path is None:
            model_path = _get_default_model_path()
            
        self.model_path = model_path

        self._ensure_model_exists()
        
        # Load ONNX model
        self.session = ort.InferenceSession(self.model_path)
        self.reset_states()
        self.pre_roll = deque(maxlen=5) # 160ms pre-roll (5 * 32ms)

    def _ensure_model_exists(self):
        if not os.path.exists(self.model_path):
            print(f"Silero VAD model not found locally. Downloading from {self.OFFICIAL_URL}...", flush=True)
            # Create directories if they don't exist
            os.makedirs(os.path.dirname(self.model_path), exist_ok=True)
            try:
                urllib.request.urlretrieve(self.OFFICIAL_URL, self.model_path)
                print(f"Successfully downloaded Silero VAD ONNX model to {self.model_path}", flush=True)
            except Exception as e:
                raise RuntimeError(f"Failed to download Silero VAD model: {str(e)}")

    def reset_states(self):
        self._state = np.zeros((2, 1, 128), dtype=np.float32)

    def process_frame(self, frame_32ms):
        # frame_32ms must be exactly 512 samples at 16000Hz float32
        if len(frame_32ms) < 512:
            frame_32ms = np.pad(frame_32ms, (0, 512 - len(frame_32ms)))
        elif len(frame_32ms) > 512:
            frame_32ms = frame_32ms[:512]
            
        ort_inputs = {
            'input': np.expand_dims(frame_32ms, axis=0),
            'state': self._state,
            'sr': np.array(16000, dtype=np.int64)
        }
        out, stateN = self.session.run(None, ort_inputs)
        self._state = stateN
        return float(out[0][0])

