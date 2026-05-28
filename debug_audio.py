# debug_audio.py
import soundcard as sc
import numpy as np

print("Capturing audio from loopback...")
print("Please play a YouTube video while this script is running!\n")

# Lấy loopback đầu tiên
loopbacks = [m for m in sc.all_microphones(include_loopback=True) 
             if 'loopback' in str(m).lower()]

print(f"Using device: {loopbacks[0]}\n")

with loopbacks[0].recorder(samplerate=16000, channels=1) as rec:
    for i in range(20):
        frame = rec.record(numframes=512)
        volume = np.abs(frame).mean()
        bars = int(volume * 500)
        print(f"Frame {i:02d} | Volume: {volume:.5f} | {'#' * bars if bars > 0 else '(silence)'}")
