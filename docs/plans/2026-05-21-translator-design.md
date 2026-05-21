# Real-Time Translator Overlay Design Document

A professional-grade real-time voice translation and subtitle overlay system utilizing Windows WASAPI loopback capture, local Silero VAD, local `faster-whisper` speech-to-text, and `Puter.js` LLM-based translation piped into an always-on-top transparent subtitle overlay.

## 1. System Architecture

```mermaid
graph TD
    subgraph Windows OS
        WASAPI[WASAPI Loopback Capture]
        Mic[Microphone Input]
    end

    subgraph Python Backend (whisper-backend.exe)
        AudioThread[Audio Capture Thread]
        VADThread[VAD & ASR Thread]
        CommandThread[stdin Command Thread]
        
        WASAPI --> AudioThread
        Mic --> AudioThread
        AudioThread -- mixed float32 32ms --> VADThread
        VADThread -- Silero VAD --> ASR[faster-whisper]
    end

    subgraph Electron Main Process (Node.js)
        MainProc[Electron Main Process]
        PuterJS[Puter.js Translation SDK]
        FIFO[Translation Queue]
        
        CommandThread -- EOF detection --> MainProc
        ASR -- JSON line over stdout --> MainProc
        MainProc -- control commands over stdin --> CommandThread
        MainProc -- raw transcripts --> FIFO
        FIFO --> PuterJS --> OverlayIPC[Subtitles IPC]
    end

    subgraph Electron UI
        OverlayWin[Transparent Overlay Window]
        SettingsWin[Settings Dashboard Window]
        
        OverlayIPC --> OverlayWin
        SettingsWin -- user actions --> MainProc
    end
```

### 1.1 Process Lifecycle & Integration
*   **Electron Main Process** spawns the Python backend as a child process using `child_process.spawn`.
*   **Development Mode:** Run `python backend/main.py`.
*   **Production Mode:** Spawns a compiled PyInstaller binary located at `process.resourcesPath/backend/whisper-backend.exe`.
*   **Hardened Termination:**
    *   Python listens for standard input EOF. If stdin is closed, it triggers a forced self-termination: `os.kill(os.getpid(), signal.SIGTERM)`.
    *   Electron hooks onto the `before-quit` app lifecycle event and explicitly signals the backend process to terminate: `pythonProcess?.kill()`.

---

## 2. Python Backend Core (Audio, VAD, ASR)

The Python backend is fully local and optimized for low-latency CPU or GPU streaming.

### 2.1 Audio Capture Thread
*   **API:** Uses the `sounddevice` library with Windows WASAPI bindings.
*   **Loopback & Mic Mixing:**
    *   Desktop audio loopback and physical microphone inputs are captured separately in 512-sample frames (exactly **32ms** at 16000Hz).
    *   Stereo signals are downmixed to mono: `mono_audio = np.mean(stereo_audio, axis=1)`.
    *   Frames are scaled by configurable gains: `mixed = (loopback * loopback_vol) + (mic * mic_vol)`.
    *   The mixed array is placed into a thread-safe synchronized queue.

### 2.2 VAD (Voice Activity Detection)
*   **Model:** Silero VAD runs locally using the lightweight ONNX runtime engine to eliminate PyTorch runtime weight.
*   **Pre-roll Ring Buffer:**
    *   A pre-roll buffer of `collections.deque(maxlen=5)` (160ms) continuously stores incoming audio frames.
    *   When the VAD transitions from silence to speech, the pre-roll buffer is prepended to the active voice recording buffer. This prevents Whisper from clipping the first syllable of sentences.
*   **Thresholding & Cutoffs:**
    *   **Start Threshold:** 0.5 probability for 2 consecutive chunks (64ms).
    *   **End Threshold:** 0.35 probability for 15 consecutive chunks (480ms).
    *   **Safeguard Cut:** Audio recording is hard-cut at 15 seconds to prevent delayed translation pipelines.

### 2.3 ASR (Speech to Text)
*   **Engine:** `faster-whisper` (based on CTranslate2).
*   **Hardware Acceleration Auto-Detection:**
    *   CUDA support is checked on boot via `ctranslate2.get_cuda_device_count() > 0`.
    *   If a GPU is found, the engine runs in `cuda` mode with `float16` weights.
    *   Otherwise, it runs in `cpu` mode with fast quantized `int8` weights.
*   **Model Caching:** Exposes configurable model sizes (`tiny`, `base`, `small`). On first-run, if models are not present locally, a status code `downloading_model` is pushed to Electron to trigger a visual onboarding UI.

---

## 3. Communication Protocol (stdin/stdout Schema)

Data is piped between Node.js and Python as JSON lines terminated by `\n` to prevent partial buffer parsing issues.

### 3.1 Python stdout (Outgoing to Electron)
*   **Status Update:**
    ```json
    {"type": "status", "state": "listening" | "transcribing" | "idle" | "downloading_model" | "error", "message": "Downloading model (size: ~140MB)..."}
    ```
*   **Transcription Result:**
    ```json
    {"type": "transcription", "text": "This is a transcribed sentence.", "duration": 1.25}
    ```

### 3.2 Python stdin (Incoming from Electron)
*   **Configuration / Control Updates:**
    ```json
    {"command": "update_settings", "loopback_vol": 1.0, "mic_vol": 0.5, "model_size": "base", "mic_enabled": true}
    ```

---

## 4. Electron Main Process & Puter.js Translation

The translation logic lives securely in the Main Process to guarantee persistence and stability.

### 4.1 Puter.js Integration & Onboarding
*   **Package:** `@heyputer/puter.js` loaded via Node.js CommonJS/ESM.
*   **Authentication Check:**
    *   On start, Electron checks Puter's connection status using `puter.auth.isSignedIn()`.
    *   If not authenticated, Electron displays a stylized "Auth Required" UI. Users can authenticate easily using Puter's web popups.

### 4.2 Re-entrant FIFO Queue & Sanitization
To avoid overlapping translation calls and prompt injections, the main process implements a strict lock-protected FIFO queue:

```javascript
let isTranslating = false;
const translationQueue = [];

function handleTranscript(rawText) {
    // 1. Sanitize the string to prevent LLM prompt injection and limit character abuse
    const safeText = rawText.replace(/"/g, "'").substring(0, 500);
    
    // 2. Queue the caption
    translationQueue.push(safeText);
    
    // 3. Prevent buffer bloat (drop oldest segments if the queue becomes stale)
    while (translationQueue.length > 3) {
        translationQueue.shift();
    }
    
    processQueue();
}

function processQueue() {
    if (isTranslating || translationQueue.length === 0) return;
    
    isTranslating = true;
    const textToTranslate = translationQueue.shift();
    
    puter.ai.chat(
        `Translate the following spoken text from ${sourceLang} to ${targetLang}. ` +
        `Output ONLY the direct translation. Do not include quotes, explanations, or introductory text. ` +
        `Spoken text: "${textToTranslate}"`,
        { model: "gpt-4o-mini" }
    ).then((res) => {
        const translatedText = res.trim();
        // Forward translated caption to overlay renderer
        if (overlayWindow && !overlayWindow.isDestroyed()) {
            overlayWindow.webContents.send("display-caption", {
                original: textToTranslate,
                translated: translatedText
            });
        }
    }).catch((err) => {
        console.error("Puter translation failure:", err);
        // Fallback to original text on error
        if (overlayWindow && !overlayWindow.isDestroyed()) {
            overlayWindow.webContents.send("display-caption", {
                original: textToTranslate,
                translated: `[Translation Error] ${textToTranslate}`
            });
        }
    }).finally(() => {
        isTranslating = false;
        processQueue(); // Keep processing
    });
}
```

---

## 5. UI Overlay & Settings Dashboard

### 5.1 Borderless Transparent Subtitle Overlay
*   **Window Flags:** Created with `transparent: true, frame: false, focusable: false, hasShadow: false`. Set to always-on-top level `"screen-saver"`.
*   **Layout Adjustments:**
    *   **Normal Captions:** Click-through enabled (`ignoreMouseEvents(true, { forward: true })`).
    *   **Edit Mode:** Click-through disabled. Shows a beautiful translucent dashed frame and resizable grid handles so users can drag and resize the subtitles layer over their active applications.
*   **Text Legibility & Design System:**
    *   **Fonts:** Fonts (e.g. `Outfit` and `Inter`) are bundled locally within the app’s `assets/fonts` folder and rendered offline using CSS `@font-face` bindings.
    *   **Legibility Engine:** Captions render inside a glassmorphic block (`backdrop-filter: blur(8px)`) with a dark, high-opacity base (`rgba(15, 23, 42, 0.7)`). Text relies on a strict 4-way outline shadow to guarantee readability over full-white game/video scenes:
        ```css
        text-shadow: 
            -2px -2px 0 #000, 
             2px -2px 0 #000, 
            -2px  2px 0 #000, 
             2px  2px 0 #000, 
             0px  3px 6px rgba(0,0,0,0.9);
        ```
    *   **Status Indicator:** Shows dynamic animated pulsing states (e.g., pulsing dots during `"transcribing"` or orange warning badges when `"downloading_model"`).

### 5.2 Settings Dashboard UI
A curated dark-mode dashboard window with:
*   Smooth HSL transitions, neon accent rings, and clean sliders.
*   Device selectors (audio/microphone) and mixer controls.
*   Target / Source language configuration (Source language defaults to auto-detect via Whisper natively by passing `language=None`).
*   Model downloader monitor widget.
