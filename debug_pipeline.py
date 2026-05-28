# debug_pipeline.py - chạy từ thư mục E:\MyTranslator
import soundcard as sc
import numpy as np
from scipy import signal
from faster_whisper import WhisperModel
import time

print("=== FULL PIPELINE TEST ===")
print("Load Whisper model...")
model = WhisperModel("base", device="cpu", compute_type="int8")
print("Model loaded!\n")

# Lấy USB loopback
loopbacks = [m for m in sc.all_microphones(include_loopback=True)
             if 'usb' in str(m).lower() and 'loopback' in str(m).lower()]
print(f"Device: {loopbacks[0]}\n")

print("Thu 10 giây audio... PHÁT VIDEO/NHẠC/NÓI GÌ ĐÓ ĐI!")
frames = []

with loopbacks[0].recorder(samplerate=48000, channels=2) as rec:
    for i in range(625):  # 625 * 512 / 48000 ≈ 6.6 giây
        frame = rec.record(numframes=512)
        mono = frame.mean(axis=1)
        mono = np.nan_to_num(mono, nan=0.0)
        resampled = signal.resample_poly(mono, 1, 3).astype(np.float32)
        frames.append(resampled)

audio = np.concatenate(frames)
print(f"\nAudio thu được: {len(audio)} samples ({len(audio)/16000:.1f} giây)")
print(f"Max volume: {np.abs(audio).max():.4f}")
print(f"Mean volume: {np.abs(audio).mean():.4f}")

print("\nGửi vào Whisper (vad_filter=True)...")
segments, info = model.transcribe(
    audio,
    vad_filter=True,
    vad_parameters=dict(threshold=0.3)
)

text = "".join([s.text for s in segments])
print(f"Detected language: {info.language}")
print(f"Kết quả: '{text}'")

if not text.strip():
    print("\n⚠️ Whisper trả về rỗng!")
    print("Thử lại KHÔNG có vad_filter...")
    segments2, info2 = model.transcribe(audio, vad_filter=False)
    text2 = "".join([s.text for s in segments2])
    print(f"Không VAD filter: '{text2}'")