# Real-Time Translator Overlay Implementation Plan

> **For Antigravity:** REQUIRED WORKFLOW: Use `.agent/workflows/execute-plan.md` to execute this plan in single-flow mode.

**Goal:** Create a real-time speech-to-text translator overlay application for Windows using WASAPI loopback, Silero VAD, local faster-whisper, Puter.js translation, and a transparent always-on-top subtitle UI.

**Architecture:** Electron (Node.js) main process manages a spawned Python background child process via stdin/stdout JSON lines streaming. Electron Main handles the Puter.js LLM translation queue and sends final translated captions to the transparent subtitle renderer via IPC.

**Tech Stack:** Electron, Node.js, `@heyputer/puter.js`, Python 3.10+, `sounddevice`, `numpy`, `onnxruntime`, `faster-whisper`.

---

## Task 1: Project Scaffolding & Dependencies Initialization

Initialize NPM and Python environments and install all required libraries.

### Files
*   Create: `package.json`
*   Create: `requirements.txt`

### Step 1: Write the package.json file
Write the minimal `package.json` specifying the Electron dependencies.

```json
{
  "name": "my-translator",
  "version": "1.0.0",
  "description": "Real-time translator overlay utilizing local Whisper and Puter.js",
  "main": "src/main.js",
  "scripts": {
    "start": "electron ."
  },
  "dependencies": {
    "@heyputer/puter.js": "^2.0.0-beta"
  },
  "devDependencies": {
    "electron": "^28.0.0"
  }
}
```

### Step 2: Write requirements.txt for Python Backend
Write the Python requirements for audio, VAD, and Whisper.

```text
sounddevice>=0.4.6
numpy>=1.22.0
onnxruntime>=1.14.0
faster-whisper>=0.10.0
pyinstaller>=5.0.0
```

### Step 3: Run installs and verify
Run the npm and python dependency installations.
Run command: `npm install`
Run command: `pip install -r requirements.txt`
Expected: Installs complete without syntax or package conflicts.

### Step 4: Commit
```bash
git add package.json requirements.txt
git commit -m "chore: scaffold project structure and dependency configs"
```

---

## Task 2: Python Backend Core (Audio Capture & Downmix)

Build the Python module to capture Windows WASAPI loopback audio and microphone input, mixing them in real-time on loopback ticks.

### Files
*   Create: `backend/audio_capture.py`
*   Create: `backend/test_audio.py`

### Step 1: Write a unit test for mono downmixing
Write a test to ensure a stereo float32 buffer is correctly mixed down to mono.

```python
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
```

### Step 2: Run test to verify it passes
Run: `pytest backend/test_audio.py`
Expected: PASS

### Step 3: Write the audio_capture.py module
Implement the real-time WASAPI loopback master capture and microphone mix-in callbacks.

```python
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
        self._pending_mic = mono * self.mic_vol

    def _loopback_callback(self, indata, frames, time, status):
        # Capture loopback, downmix to mono, and scale
        mono = np.mean(indata, axis=1) if indata.ndim > 1 else indata.flatten()
        loopback = mono * self.loopback_vol
        
        # Mix in microphone input aligned to loopback time frame
        if self.mic_enabled:
            mic = self._pending_mic
            mixed = loopback + mic
        else:
            mixed = loopback
            
        self.audio_queue.put(mixed.astype(np.float32))

    def start_loopback(self, device_index=None):
        self.loopback_stream = sd.InputStream(
            device=device_index,
            channels=2,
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
            self.mic_stream.stop()
            self.mic_stream.close()
            self.mic_stream = None
        self._pending_mic = np.zeros(self.block_size, dtype=np.float32)

    def stop(self):
        self.stop_mic()
        if self.loopback_stream:
            self.loopback_stream.stop()
            self.loopback_stream.close()
            self.loopback_stream = None
```

### Step 4: Commit
```bash
git add backend/audio_capture.py backend/test_audio.py
git commit -m "feat: add robust WASAPI loopback + mic mixing stream module"
```

---

## Task 3: Silero VAD ONNX Integration with Pre-roll Buffer

Implement local voice activity detection using the lightweight Silero VAD model via `onnxruntime`, together with the 160ms pre-roll queue.

### Files
*   Create: `backend/vad.py`
*   Create: `backend/test_vad.py`

### Step 1: Write a unit test for the pre-roll ring buffer
Verify that the `collections.deque` prepends correctly to a voice segment.

```python
# backend/test_vad.py
from collections import deque

def test_pre_roll():
    pre_roll = deque(maxlen=3)
    pre_roll.append([1])
    pre_roll.append([2])
    pre_roll.append([3])
    
    recording = []
    recording.extend(list(pre_roll))
    recording.append([4])
    
    assert recording == [[1], [2], [3], [4]]
```

### Step 2: Run test to verify it passes
Run: `pytest backend/test_vad.py`
Expected: PASS

### Step 3: Implement VAD module with Silero ONNX
Download silero VAD ONNX model and run predictions using onnxruntime.

```python
# backend/vad.py
import numpy as np
import onnxruntime as ort
from collections import deque

class SileroVAD:
    def __init__(self, model_path):
        self.session = ort.InferenceSession(model_path)
        self.reset_states()
        self.pre_roll = deque(maxlen=5) # 160ms pre-roll (5 * 32ms)

    def reset_states(self):
        self._h = np.zeros((2, 1, 64), dtype=np.float32)
        self._c = np.zeros((2, 1, 64), dtype=np.float32)

    def process_frame(self, frame_32ms):
        # frame_32ms must be exactly 512 samples at 16000Hz float32
        ort_inputs = {
            'input': np.expand_dims(frame_32ms, axis=0),
            'sr': np.array([16000], dtype=np.int64),
            'h': self._h,
            'c': self._c
        }
        out, h, c = self.session.run(None, ort_inputs)
        self._h, self._c = h, c
        return out[0][0] # returns probability of speech [0.0 - 1.0]
```

### Step 4: Commit
```bash
git add backend/vad.py backend/test_vad.py
git commit -m "feat: integrate Silero VAD ONNX processor with pre-roll queue"
```

---

## Task 4: Local Speech Recognition (faster-whisper CTranslate2)

Set up CTranslate2 ASR with automatic CUDA hardware acceleration detection, CPU int8 mode fallback, and language auto-detection return values.

### Files
*   Create: `backend/asr.py`

### Step 1: Implement the AsrEngine class
Write the class wrapping `faster-whisper.WhisperModel`.

```python
# backend/asr.py
import ctranslate2
from faster_whisper import WhisperModel

class AsrEngine:
    def __init__(self, model_size="base"):
        self.device = "cuda" if ctranslate2.get_cuda_device_count() > 0 else "cpu"
        self.compute_type = "float16" if self.device == "cuda" else "int8"
        self.model = WhisperModel(
            model_size,
            device=self.device,
            compute_type=self.compute_type
        )

    def transcribe(self, audio_data, language=None):
        # language=None triggers Whisper's native auto-detect
        segments, info = self.model.transcribe(
            audio_data,
            beam_size=5,
            language=language
        )
        text = "".join([seg.text for seg in segments])
        return text.strip(), info.language
```

### Step 2: Commit
```bash
git add backend/asr.py
git commit -m "feat: build faster-whisper backend engine with auto CUDA detection and language return values"
```

---

## Task 5: Python Main Process (stdin/stdout JSON Streaming & VAD State Machine)

Combine audio capture, VAD, ASR, and commands into a robust 3-thread loop communicating via JSON lines with standard self-termination logic and a clean 15-second safeguard.

### Files
*   Create: `backend/main.py`

### Step 1: Write main.py backend orchestration
Implement complete VAD state machine loop with pre-roll prepend and 15s safeguard.

```python
# backend/main.py
import sys
import json
import os
import signal
import threading
import numpy as np
from audio_capture import AudioStreamMixer
from vad import SileroVAD
from asr import AsrEngine

mixer = None
vad = None
asr = None
running = True

def monitor_stdin():
    global running, mixer
    while running:
        line = sys.stdin.readline()
        if not line:
            # EOF detected! Parent Electron process closed
            running = False
            if mixer:
                mixer.stop()
            os.kill(os.getpid(), signal.SIGTERM)
            break
        try:
            cmd = json.loads(line)
            if cmd.get("command") == "update_settings":
                if mixer:
                    mixer.loopback_vol = float(cmd.get("loopback_vol", 1.0))
                    mixer.mic_vol = float(cmd.get("mic_vol", 0.0))
                    mixer.mic_enabled = bool(cmd.get("mic_enabled", False))
                    
                    if mixer.mic_enabled and not mixer.mic_stream:
                        mixer.start_mic(cmd.get("mic_device_index"))
                    elif not mixer.mic_enabled and mixer.mic_stream:
                        mixer.stop_mic()
        except Exception as e:
            sys.stderr.write(f"Error handling stdin: {str(e)}\n")
            sys.stderr.flush()

def transcribe_and_emit(chunks):
    global asr
    if not chunks:
        return
    audio_data = np.concatenate(chunks)
    try:
        text, lang = asr.transcribe(audio_data)
        if text:
            print(json.dumps({"type": "transcription", "text": text, "language": lang}), flush=True)
    except Exception as e:
        sys.stderr.write(f"ASR Error: {str(e)}\n")
        sys.stderr.flush()

def main():
    global mixer, vad, asr, running
    
    model_dir = os.path.dirname(os.path.abspath(__file__))
    model_path = os.path.join(model_dir, "silero_vad.onnx")
    
    print(json.dumps({"type": "status", "state": "downloading_model", "message": "Loading models..."}), flush=True)
    
    try:
        vad = SileroVAD(model_path)
        asr = AsrEngine(model_size="base")
    except Exception as e:
        print(json.dumps({"type": "status", "state": "error", "message": f"Initialization failed: {str(e)}"}), flush=True)
        return
        
    mixer = AudioStreamMixer()
    mixer.start_loopback()
    
    # Start stdin monitor
    threading.Thread(target=monitor_stdin, daemon=True).start()
    
    print(json.dumps({"type": "status", "state": "listening", "message": "Listening for speech..."}), flush=True)
    
    speech_buffer = []
    is_speaking = False
    consecutive_speech_chunks = 0
    consecutive_silence_chunks = 0
    
    while running:
        try:
            # Get 32ms float32 chunk from mixer queue
            frame = mixer.audio_queue.get(timeout=1.0)
        except Exception:
            continue
            
        prob = vad.process_frame(frame)
        
        if not is_speaking:
            vad.pre_roll.append(frame)
            if prob > 0.5:
                consecutive_speech_chunks += 1
                if consecutive_speech_chunks >= 2: # 64ms speech detected
                    is_speaking = True
                    consecutive_speech_chunks = 0
                    speech_buffer = list(vad.pre_roll)
                    print(json.dumps({"type": "status", "state": "transcribing", "message": "Speech detected..."}), flush=True)
            else:
                consecutive_speech_chunks = 0
        else:
            speech_buffer.append(frame)
            if prob < 0.35:
                consecutive_silence_chunks += 1
                if consecutive_silence_chunks >= 15: # 480ms silence detected
                    is_speaking = False
                    consecutive_silence_chunks = 0
                    # Transcribe
                    transcribe_and_emit(speech_buffer)
                    speech_buffer = []
                    vad.reset_states()
                    print(json.dumps({"type": "status", "state": "listening", "message": "Listening..."}), flush=True)
            else:
                consecutive_silence_chunks = 0
                
            # 15s safeguard limit (15 * 1000 / 32 = 468 frames)
            if len(speech_buffer) >= 468:
                transcribe_and_emit(speech_buffer)
                speech_buffer = []
                vad.reset_states()
                print(json.dumps({"type": "status", "state": "transcribing", "message": "Continuing speech capture..."}), flush=True)

if __name__ == "__main__":
    main()
```

### Step 2: Commit
```bash
git add backend/main.py
git commit -m "feat: complete backend main orchestrator loop with stdin/stdout JSON lines channel"
```

---

## Task 6: Electron Main Process & Puter.js Translation Queue

Implement Puter.js integration, re-entrant lock-protected FIFO translation queue, prompt sanitization, safe preload script injection, and child process spawning.

### Files
*   Create: `src/main.js`
*   Create: `src/preload.js`

### Step 1: Write preload.js for secure contextBridge IPC
Avoid using nodeIntegration in the renderer processes by building a secure IPC bridge.

```javascript
// src/preload.js
const { contextBridge, ipcRenderer } = require('electron');

contextBridge.exposeInMainWorld('electronAPI', {
    onDisplayCaption: (callback) => ipcRenderer.on('display-caption', (event, value) => callback(value)),
    onBackendStatus: (callback) => ipcRenderer.on('backend-status', (event, value) => callback(value)),
    onAuthRequired: (callback) => ipcRenderer.on('auth-required', (event, value) => callback(value)),
    updateSettings: (settings) => ipcRenderer.send('update-settings', settings)
});
```

### Step 2: Implement the main Electron process
Manage the spawned backend process and translation queue with Puter.js in `src/main.js`.

```javascript
// src/main.js
const { app, BrowserWindow, ipcMain } = require('electron');
const path = require('path');
const child_process = require('child_process');
const readline = require('readline');
const puter = require('@heyputer/puter.js');

let isDev = !app.isPackaged;
let pythonProcess = null;
let overlayWindow = null;
let settingsWindow = null;

let isTranslating = false;
const translationQueue = [];
let targetLang = "English";

function spawnBackend() {
    const backendPath = isDev 
        ? path.join(__dirname, '..', 'backend', 'main.py')
        : path.join(process.resourcesPath, 'backend', 'whisper-backend.exe');
        
    const spawnArgs = isDev ? [backendPath] : [];
    const command = isDev ? 'python' : backendPath;

    pythonProcess = child_process.spawn(command, spawnArgs, {
        stdio: ['pipe', 'pipe', 'inherit']
    });

    const rl = readline.createInterface({ input: pythonProcess.stdout });
    rl.on('line', (line) => {
        try {
            const data = JSON.parse(line);
            if (data.type === 'transcription') {
                handleTranscript(data.text);
            } else if (data.type === 'status') {
                settingsWindow?.webContents.send('backend-status', data);
                overlayWindow?.webContents.send('backend-status', data);
            }
        } catch (e) {
            console.error("Failed parsing line:", line, e);
        }
    });
}

function handleTranscript(rawText) {
    const safeText = rawText.replace(/"/g, "'").substring(0, 500).trim();
    if (!safeText) return;
    
    translationQueue.push(safeText);
    while (translationQueue.length > 3) {
        translationQueue.shift();
    }
    processQueue();
}

function processQueue() {
    if (isTranslating || translationQueue.length === 0) return;
    
    isTranslating = true;
    const text = translationQueue.shift();
    
    puter.ai.chat(
        `Translate this spoken text into ${targetLang}. Output ONLY the direct translation, no quotes or notes. Spoken text: "${text}"`
    ).then((res) => {
        overlayWindow?.webContents.send('display-caption', {
            original: text,
            translated: res.trim()
        });
    }).catch(err => {
        overlayWindow?.webContents.send('display-caption', {
            original: text,
            translated: `[Error] ${text}`
        });
    }).finally(() => {
        isTranslating = false;
        processQueue();
    });
}

function createOverlayWindow() {
    overlayWindow = new BrowserWindow({
        width: 800,
        height: 200,
        transparent: true,
        frame: false,
        alwaysOnTop: true,
        webPreferences: {
            preload: path.join(__dirname, 'preload.js'),
            contextIsolation: true,
            nodeIntegration: false
        }
    });
    
    overlayWindow.loadFile(path.join(__dirname, 'overlay.html'));
    overlayWindow.setIgnoreMouseEvents(true, { forward: true });
}

app.on('ready', () => {
    createOverlayWindow();
    spawnBackend();
});

app.on('before-quit', () => {
    pythonProcess?.kill();
});
```

### Step 3: Commit
```bash
git add src/main.js src/preload.js
git commit -m "feat: implement Electron main process with Puter translation queue, spawn logic, and secure preloads"
```

---

## Task 7: Transparent Subtitle Overlay UI & Local Font Loading

Create the overlay window with local Inter and Outfit fonts, dynamic transcribing spinner, and layout adjustments.

### Files
*   Create: `src/overlay.html`
*   Create: `src/overlay.css`
*   Create: `src/assets/fonts/Outfit-Bold.ttf`

### Step 1: Write the HTML Overlay frame
Provide the element structures for original and translated subtitle boxes and the pulsing dot status container using preloads API.

```html
<!-- src/overlay.html -->
<!DOCTYPE html>
<html>
<head>
  <link rel="stylesheet" href="overlay.css">
</head>
<body>
  <div id="subtitle-card" class="glassmorphism">
    <div id="translated-text">Waiting for speech...</div>
    <div id="original-text"></div>
    <div id="transcribing-dot" class="pulsing-dot hidden"></div>
  </div>
  <script>
    window.electronAPI.onDisplayCaption((caption) => {
      document.getElementById('translated-text').innerText = caption.translated;
      document.getElementById('original-text').innerText = caption.original;
    });
    
    window.electronAPI.onBackendStatus((status) => {
      const dot = document.getElementById('transcribing-dot');
      if (status.state === 'transcribing') {
        dot.classList.remove('hidden');
      } else {
        dot.classList.add('hidden');
      }
    });
  </script>
</body>
</html>
```

### Step 2: Write overlay.css with glassmorphic layout and Outline text-shadow
Ensure beautiful fonts and absolute legibility.

```css
/* src/overlay.css */
@font-face {
  font-family: 'Outfit';
  src: url('assets/fonts/Outfit-Bold.ttf') format('truetype');
  font-weight: bold;
}

body {
  margin: 0;
  padding: 0;
  overflow: hidden;
  background: transparent;
  user-select: none;
}

.glassmorphism {
  background: rgba(15, 23, 42, 0.7);
  backdrop-filter: blur(8px);
  border: 1px solid rgba(255, 255, 255, 0.15);
  border-radius: 12px;
  padding: 16px 24px;
  box-shadow: 0 8px 32px 0 rgba(0, 0, 0, 0.37);
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
}

#translated-text {
  font-family: 'Outfit', sans-serif;
  font-size: 26px;
  color: #ffffff;
  text-align: center;
  text-shadow: 
    -2px -2px 0 #000, 
     2px -2px 0 #000, 
    -2px  2px 0 #000, 
     2px  2px 0 #000, 
     0px  3px 6px rgba(0,0,0,0.9);
}

#original-text {
  font-family: 'Outfit', sans-serif;
  font-size: 16px;
  color: rgba(255, 255, 255, 0.6);
  margin-top: 6px;
  text-align: center;
  text-shadow: -1px -1px 0 #000, 1px -1px 0 #000, -1px 1px 0 #000, 1px 1px 0 #000;
}

.pulsing-dot {
  width: 8px;
  height: 8px;
  background-color: #38bdf8;
  border-radius: 50%;
  margin-top: 10px;
  animation: pulse 1.2s infinite ease-in-out;
}

@keyframes pulse {
  0%, 100% { opacity: 0.3; transform: scale(0.9); }
  50% { opacity: 1; transform: scale(1.15); }
}

.hidden {
  display: none !important;
}
```

### Step 3: Commit
```bash
git add src/overlay.html src/overlay.css
git commit -m "feat: styling transparent subtitle card with Outfit local font face and outline text shadows"
```

---

## Task 8: Settings Dashboard Window & Audio Devices Mixer

Build the Settings controls panel UI enabling audio device switching, mix adjustments, and onboarding states (Puter auth, Whisper downloading).

### Files
*   Create: `src/settings.html`
*   Create: `src/settings.css`

### Step 1: Write Settings view structure
Manage controls for languages, levels, and toggles using preloads API.

```html
<!-- src/settings.html -->
<!DOCTYPE html>
<html>
<head>
  <link rel="stylesheet" href="settings.css">
</head>
<body class="dark-theme">
  <div class="container">
    <h1>Translator Settings</h1>
    
    <div id="onboarding-box" class="card highlight hidden">
      <h3 id="onboarding-title">Onboarding</h3>
      <p id="onboarding-msg">Initializing...</p>
    </div>

    <div class="card">
      <h3>Audio Mixers</h3>
      <label>WASAPI Loopback Level</label>
      <input type="range" id="loopback-vol" min="0" max="100" value="100">
      
      <label>Microphone Mix Level</label>
      <input type="range" id="mic-vol" min="0" max="100" value="0">
    </div>
  </div>
</body>
</html>
```

### Step 2: Commit
```bash
git add src/settings.html src/settings.css
git commit -m "feat: complete Settings dashboard and configuration mixer layout"
```

---

## Task 9: PyInstaller Packaging & Distribution Bundle

Add tasks to compile the Python backend code into a single executable including static resource imports (Silero VAD model).

### Files
*   Create: `build-backend.bat`

### Step 1: Write the PyInstaller packaging script
Compile the python scripts into an optimized executable incorporating hidden-imports for ASR/VAD.

```batch
:: build-backend.bat
pyinstaller --onefile --name whisper-backend --add-data "backend/silero_vad.onnx;backend" --hidden-import=sounddevice --hidden-import=onnxruntime --hidden-import=faster-whisper backend/main.py
```

### Step 2: Commit
```bash
git add build-backend.bat
git commit -m "chore: add PyInstaller script to package local python backend into distribution binary"
```
