import time
import queue
import numpy as np
import soundfile as sf
import soundcard as sc

def record_audio(device_name=None, duration=5, sr=16000):
    all_loopbacks = [m for m in sc.all_microphones(include_loopback=True) if 'loopback' in str(m).lower()]
    device = all_loopbacks[0]
    if device_name:
        matches = [m for m in all_loopbacks if device_name.lower() in str(m).lower()]
        if matches:
            device = matches[0]
            
    print(f"Using device: {device}")
    
    frames = []
    with device.recorder(samplerate=sr, channels=1, blocksize=512) as rec:
        print(f"Recording {duration}s...")
        for _ in range(int(duration * sr / 512)):
            frame = rec.record(numframes=512)
            frames.append(frame[:, 0])
            
    audio = np.concatenate(frames)
    sf.write('test_output.wav', audio, sr)
    print("Saved test_output.wav")
    print(f"Max amp: {np.max(np.abs(audio))}")

if __name__ == '__main__':
    record_audio('<Loopback Speakers (4- USB Audio Device) (2 channels)>')
