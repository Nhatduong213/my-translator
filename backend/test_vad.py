# backend/test_vad.py
from collections import deque

def test_pre_roll():
    pre_roll = deque(maxlen=5)
    pre_roll.append([1])
    pre_roll.append([2])
    pre_roll.append([3])
    pre_roll.append([4])
    pre_roll.append([5])
    
    recording = []
    # Speech starts - prepend pre-roll to recording
    recording.extend(list(pre_roll))
    recording.append([6])
    
    assert recording == [[1], [2], [3], [4], [5], [6]]

def test_silero_vad_execution():
    from vad import SileroVAD
    import numpy as np
    
    # Initialize VAD (will trigger down-loader if not present)
    vad = SileroVAD()
    
    # Process a silent frame (512 zeros)
    silent_frame = np.zeros(512, dtype=np.float32)
    prob = vad.process_frame(silent_frame)
    
    # Probability of speech for silence should be very low (close to 0.0)
    assert isinstance(prob, float)
    assert 0.0 <= prob <= 1.0
    assert prob < 0.1

