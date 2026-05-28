# backend/main.py
import sys
import os

# Fix for PyInstaller --noconsole mode NoneType streams
if sys.stdout is None:
    sys.stdout = open(os.devnull, 'w')
if sys.stderr is None:
    sys.stderr = open(os.devnull, 'w')

import json
import signal
import threading
import time
import numpy as np

from audio_capture import AudioStreamMixer
from asr import AsrEngine

mixer = None
vad = None
asr = None
running = True
source_lang = None

def handle_exit(signum, frame):
    global running, mixer
    sys.stderr.write(f"Received exit signal: {signum}\n")
    sys.stderr.flush()
    running = False
    if mixer:
        try:
            mixer.stop()
        except Exception:
            pass
    sys.exit(0)

# Register signals for clean exit
signal.signal(signal.SIGINT, handle_exit)
signal.signal(signal.SIGTERM, handle_exit)

def monitor_stdin():
    global running, mixer, source_lang
    sys.stderr.write("Stdin monitor thread started.\n")
    sys.stderr.flush()
    while running:
        try:
            line = sys.stdin.readline()
            if not line:
                # EOF detected (parent process closed stdin)
                sys.stderr.write("EOF detected on stdin, self-terminating.\n")
                sys.stderr.flush()
                running = False
                if mixer:
                    mixer.stop()
                # Use os._exit to immediately kill all threads and stop process
                os._exit(0)
            
            cmd = json.loads(line.strip())
            if cmd.get("command") == "update_settings":
                # Update source language
                lang_val = cmd.get("source_lang", "auto")
                if lang_val == "auto" or not lang_val:
                    source_lang = None
                else:
                    source_lang = str(lang_val)
                sys.stderr.write(f"Source language set to: {source_lang}\n")
                
                if mixer:
                    # Update volumes
                    mixer.loopback_vol = float(cmd.get("loopback_vol", 1.0))
                    mixer.mic_vol = float(cmd.get("mic_vol", 0.0))
                    
                    # Update mic enabled state
                    new_mic_enabled = bool(cmd.get("mic_enabled", False))
                    mic_device_index = cmd.get("mic_device_index", None)
                    if isinstance(mic_device_index, float):
                        mic_device_index = int(mic_device_index)
                    
                    if new_mic_enabled and not mixer.mic_enabled:
                        mixer.mic_enabled = True
                        mixer.start_mic(mic_device_index)
                        sys.stderr.write(f"Microphone started with index: {mic_device_index}\n")
                    elif not new_mic_enabled and mixer.mic_enabled:
                        mixer.mic_enabled = False
                        mixer.stop_mic()
                        sys.stderr.write("Microphone stopped.\n")
                    elif new_mic_enabled and mixer.mic_enabled and mixer.mic_stream is None:
                        # Safety fallback
                        pass
                    
                    # Update loopback device
                    loopback_device = cmd.get("loopback_device", None)
                    if loopback_device and loopback_device != "":
                        sys.stderr.write(f"Switching loopback to: {loopback_device}\n")
                        mixer.switch_loopback(loopback_device)
                        sys.stderr.flush()
                        
        except Exception as e:
            sys.stderr.write(f"Error handling stdin: {str(e)}\n")
            sys.stderr.flush()

def transcribe_and_emit(chunks):
    global asr, source_lang
    if not chunks:
        return
    
    # Mix audio chunks into a single audio buffer
    audio_data = np.concatenate(chunks)
    
    # Whisper expects float32 between -1.0 and 1.0 (though minor overflows are generally fine)
    # Perform a fast peak normalization if peak is extreme to protect Whisper
    peak = np.max(np.abs(audio_data))
    if peak > 1.5:
        audio_data = audio_data / peak
        
    try:
        text, lang = asr.transcribe(audio_data, language=source_lang)
        if text:
            print(json.dumps({"type": "transcription", "text": text, "language": lang}), flush=True)
    except Exception as e:
        sys.stderr.write(f"ASR Error: {str(e)}\n")
        sys.stderr.flush()


def get_audio_devices():
    import soundcard as sc
    loopbacks = [str(m) for m in sc.all_microphones(include_loopback=True)
                 if 'loopback' in str(m).lower()]
    mics = [str(m) for m in sc.all_microphones(include_loopback=False)]
    return {
        "loopbacks": [{"name": n} for n in loopbacks],
        "mics": [{"name": m} for m in mics]
    }

def main():
    global mixer, vad, asr, running
    
    print(json.dumps({"type": "status", "state": "downloading_model", "message": "Loading models..."}), flush=True)
    
    try:
        # Initialize faster-whisper base model
        asr = AsrEngine(model_size="base")
    except Exception as e:
        print(json.dumps({"type": "status", "state": "error", "message": f"Initialization failed: {str(e)}"}), flush=True)
        sys.stderr.write(f"Init exception: {str(e)}\n")
        sys.stderr.flush()
        return
        
    mixer = AudioStreamMixer()
    
    # Find WASAPI loopback device and start it
    try:
        mixer.start_loopback()
        sys.stderr.write("AudioStreamMixer loopback stream started successfully.\n")
    except Exception as e:
        sys.stderr.write(f"Failed to start loopback: {str(e)}\n")
        print(json.dumps({"type": "status", "state": "error", "message": f"Failed to start loopback stream: {str(e)}"}), flush=True)
        return
        
    sys.stderr.flush()
    
    # Start stdin command listener thread
    stdin_thread = threading.Thread(target=monitor_stdin, daemon=True)
    stdin_thread.start()
    
    print(json.dumps({"type": "status", "state": "devices", "devices": get_audio_devices()}), flush=True)
    print(json.dumps({"type": "status", "state": "listening", "message": "Listening..."}), flush=True)
    
    SAMPLE_RATE = 16000
    MAX_SECONDS = 8
    MIN_SECONDS = 2
    SILENCE_THRESHOLD = 0.008
    SILENCE_FRAMES = 20
    
    MAX_SIZE = SAMPLE_RATE * MAX_SECONDS
    MIN_SIZE = SAMPLE_RATE * MIN_SECONDS

    buffer = []
    silence_count = 0

    while running:
        try:
            # 32ms float32 chunk from mixer queue (512 samples at 16kHz)
            chunk = mixer.audio_queue.get(timeout=0.5)
        except Exception:
            continue
            
        buffer.extend(chunk)
        vol = np.abs(chunk).max()
        
        # Đếm silence
        if vol < SILENCE_THRESHOLD:
            silence_count += 1
        else:
            silence_count = 0
            
        should_transcribe = (
            len(buffer) >= MAX_SIZE or
            (len(buffer) >= MIN_SIZE and silence_count >= SILENCE_FRAMES)
        )
        
        if should_transcribe:
            audio_data = np.array(buffer, dtype=np.float32)
            buffer = []
            silence_count = 0
            
            # Send directly to Whisper with built-in VAD
            transcribe_and_emit([audio_data])

if __name__ == "__main__":
    main()
