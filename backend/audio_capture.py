# backend/audio_capture.py
import queue
import threading
import numpy as np
import soundcard as sc
from scipy import signal as scipy_signal

class AudioStreamMixer:
    def __init__(self, sample_rate=16000, block_size=512):
        self.sample_rate = sample_rate
        self.block_size = block_size
        self.audio_queue = queue.Queue()
        self.loopback_vol = 1.0
        self.mic_vol = 0.0
        self.mic_enabled = False

        self._loopback_running = False
        self._mic_running = False
        self._loopback_thread = None
        self._mic_thread = None
        self._pending_mic = np.zeros(block_size, dtype=np.float32)

        self.loopback_device = None
        self.mic_device = None

    @staticmethod
    def list_loopback_devices():
        return sc.all_microphones(include_loopback=True)

    @staticmethod
    def list_speakers():
        return sc.all_speakers()

    def start_loopback(self, device_name=None):
        """Bắt system audio qua WASAPI loopback"""
        self._loopback_running = True

        # Tìm loopback device
        all_loopbacks = [m for m in sc.all_microphones(include_loopback=True)
                         if 'loopback' in str(m).lower()]

        if device_name:
            # User chọn thủ công từ settings
            matches = [m for m in all_loopbacks if device_name.lower() in str(m).lower()]
            self.loopback_device = matches[0] if matches else None
        else:
            # Tự động tìm loopback khớp với default speaker của Windows
            try:
                default_speaker_name = sc.default_speaker().name
                matches = [m for m in all_loopbacks 
                          if default_speaker_name.lower() in str(m).lower()]
                self.loopback_device = matches[0] if matches else all_loopbacks[0]
                print(f"[AUDIO] Default speaker: {default_speaker_name}", flush=True)
                print(f"[AUDIO] Dùng loopback: {self.loopback_device}", flush=True)
            except Exception:
                self.loopback_device = all_loopbacks[0] if all_loopbacks else None

        if self.loopback_device is None:
            raise RuntimeError("Không tìm thấy WASAPI loopback device!")

        self._loopback_thread = threading.Thread(
            target=self._loopback_loop, daemon=True
        )
        self._loopback_thread.start()
        
    def switch_loopback(self, device_name):
        self._loopback_running = False
        if self._loopback_thread and self._loopback_thread.is_alive():
            self._loopback_thread.join(timeout=1.0)
        self.start_loopback(device_name)

    def _loopback_loop(self):
        try:
            with self.loopback_device.recorder(
                samplerate=48000,       # thu ở 48000Hz
                channels=2,
                blocksize=self.block_size
            ) as rec:
                while self._loopback_running:
                    frame = rec.record(numframes=self.block_size)
                    mono = frame.mean(axis=1).astype(np.float32) * self.loopback_vol
                    mono = np.nan_to_num(mono, nan=0.0)
                    
                    # Resample 48000Hz → 16000Hz
                    resampled = scipy_signal.resample_poly(mono, 1, 3).astype(np.float32)
                    
                    if self.mic_enabled:
                        mixed = resampled + self._pending_mic
                    else:
                        mixed = resampled

                    self.audio_queue.put(mixed)
        except Exception as e:
            print(f"[AUDIO ERROR] Loopback thread crashed: {e}", flush=True)

    def start_mic(self, device_name=None):
        """Bắt microphone"""
        all_mics = [m for m in sc.all_microphones(include_loopback=False)]

        if device_name:
            matches = [m for m in all_mics if device_name.lower() in str(m).lower()]
            self.mic_device = matches[0] if matches else all_mics[0]
        else:
            self.mic_device = all_mics[0] if all_mics else None

        if self.mic_device is None:
            return

        self._mic_running = True
        self._mic_thread = threading.Thread(
            target=self._mic_loop, daemon=True
        )
        self._mic_thread.start()

    def _mic_loop(self):
        try:
            with self.mic_device.recorder(
                samplerate=48000,
                channels=1,
                blocksize=self.block_size
            ) as rec:
                while self._mic_running and self.mic_enabled:
                    frame = rec.record(numframes=self.block_size)
                    mono = frame.flatten().astype(np.float32)
                    mono = np.nan_to_num(mono, nan=0.0)
                    # Resample 48000 → 16000
                    resampled = scipy_signal.resample_poly(mono, 1, 3).astype(np.float32)
                    self._pending_mic = resampled * self.mic_vol
        except Exception as e:
            print(f"[AUDIO ERROR] Mic thread crashed: {e}", flush=True)

    def stop_mic(self):
        self.mic_enabled = False
        self._mic_running = False
        self._pending_mic = np.zeros(self.block_size, dtype=np.float32)

    def stop(self):
        self._loopback_running = False
        self._mic_running = False
        self._pending_mic = np.zeros(self.block_size, dtype=np.float32)
