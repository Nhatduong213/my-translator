# backend/audio_capture.py
import queue
import sounddevice as sd
import numpy as np

class AudioStreamMixer:
    def __init__(self, sample_rate=16000, block_size=512):
        self.sample_rate = sample_rate
        self.block_size = block_size
        self.audio_queue = queue.Queue()
        self.loopback_vol = 1.0
        self.mic_vol = 0.0
        self.mic_enabled = False
        
        self.loopback_stream = None
        self.mic_stream = None
        self._pending_mic = np.zeros(block_size, dtype=np.float32)

    def _mic_callback(self, indata, frames, time, status):
        # Capture mic, downmix to mono, and scale
        mono = np.mean(indata, axis=1) if indata.ndim > 1 else indata.flatten()
        # Ensure block size matches exactly
        if len(mono) < self.block_size:
            mono = np.pad(mono, (0, self.block_size - len(mono)))
        elif len(mono) > self.block_size:
            mono = mono[:self.block_size]
        self._pending_mic = mono * self.mic_vol

    def _loopback_callback(self, indata, frames, time, status):
        # Capture loopback, downmix to mono (if stereo/multi-channel), and scale
        if indata.ndim > 1 and indata.shape[1] > 1:
            mono = np.mean(indata, axis=1)
        else:
            mono = indata.flatten()

        if len(mono) < self.block_size:
            mono = np.pad(mono, (0, self.block_size - len(mono)))
        elif len(mono) > self.block_size:
            mono = mono[:self.block_size]
            
        loopback = mono * self.loopback_vol
        
        # Mix in microphone input aligned to loopback time frame
        if self.mic_enabled:
            mic = self._pending_mic
            mixed = loopback + mic
        else:
            mixed = loopback
            
        self.audio_queue.put(mixed.astype(np.float32))

    def start_loopback(self, device_index=None):
        # If device_index is None, we find the default WASAPI loopback device
        if device_index is None:
            device_index = self.find_wasapi_loopback_device()
            
        try:
            device_info = sd.query_devices(device_index)
            channels = min(device_info.get('max_input_channels', 2), 2)
            if channels < 1:
                channels = 1
        except Exception:
            channels = 1

        self.loopback_stream = sd.InputStream(
            device=device_index,
            channels=channels,
            samplerate=self.sample_rate,
            blocksize=self.block_size,
            callback=self._loopback_callback
        )
        self.loopback_stream.start()

    def start_mic(self, device_index=None):
        self.mic_stream = sd.InputStream(
            device=device_index,
            channels=1,
            samplerate=self.sample_rate,
            blocksize=self.block_size,
            callback=self._mic_callback
        )
        self.mic_stream.start()

    def stop_mic(self):
        if self.mic_stream:
            try:
                self.mic_stream.stop()
                self.mic_stream.close()
            except Exception:
                pass
            self.mic_stream = None
        self._pending_mic = np.zeros(self.block_size, dtype=np.float32)

    def stop(self):
        self.stop_mic()
        if self.loopback_stream:
            try:
                self.loopback_stream.stop()
                self.loopback_stream.close()
            except Exception:
                pass
            self.loopback_stream = None

    @staticmethod
    def find_wasapi_loopback_device():
        # Query devices to find WASAPI loopback
        try:
            wasapi_info = sd.query_hostapis()
            wasapi_api_index = -1
            for api in wasapi_info:
                if 'WASAPI' in api['name']:
                    wasapi_api_index = api['index']
                    break
            
            if wasapi_api_index != -1:
                devices = sd.query_devices()
                for dev in devices:
                    if dev['hostapi'] == wasapi_api_index and dev['max_input_channels'] > 0 and 'loopback' in dev['name'].lower():
                        return dev['index']
        except Exception:
            pass
        return None
