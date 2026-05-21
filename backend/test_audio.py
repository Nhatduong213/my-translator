# backend/test_audio.py
import numpy as np

def downmix_stereo_to_mono(stereo_data):
    if len(stereo_data.shape) > 1 and stereo_data.shape[1] > 1:
        return np.mean(stereo_data, axis=1)
    return stereo_data

def test_downmix():
    stereo = np.array([[1.0, -1.0], [0.5, 0.5]], dtype=np.float32)
    mono = downmix_stereo_to_mono(stereo)
    expected = np.array([0.0, 0.5], dtype=np.float32)
    assert np.allclose(mono, expected)

def test_mixer_initialization():
    from audio_capture import AudioStreamMixer
    mixer = AudioStreamMixer()
    assert mixer.loopback_vol == 1.0
    assert mixer.mic_vol == 0.0
    assert not mixer.mic_enabled

