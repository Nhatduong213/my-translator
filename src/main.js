// src/main.js
const { app, BrowserWindow, ipcMain, globalShortcut } = require('electron');
const path = require('path');
const fs = require('fs');
const child_process = require('child_process');
const readline = require('readline');
let init = null;
let getAuthToken = null;

async function loadPuter() {
    try {
        const module = await import('@heyputer/puter.js/src/init.cjs');
        init = module.init;
        getAuthToken = module.getAuthToken;
        console.log("Puter SDK loaded dynamically.");
    } catch (e) {
        console.error("Failed to load Puter SDK dynamically:", e);
    }
}


let isDev = !app.isPackaged;
let pythonProcess = null;
let overlayWindow = null;
let settingsWindow = null;

let isTranslating = false;
const translationQueue = [];
let puter = null;

// Global cache for latest status & devices
let latestStatus = { state: 'downloading_model', message: 'Loading models...' };
let latestDevices = [];

// Local config management
const configPath = path.join(app.getPath('userData'), 'config.json');
let config = {
    loopback_vol: 1.0,
    mic_vol: 0.0,
    mic_enabled: false,
    mic_device_index: null,
    source_lang: "auto",
    target_lang: "English",
    puterToken: "",
    isLayoutEditMode: false
};

function loadConfig() {
    try {
        if (fs.existsSync(configPath)) {
            const data = fs.readFileSync(configPath, 'utf8');
            config = { ...config, ...JSON.parse(data) };
        }
    } catch (e) {
        console.error("Failed to load config:", e);
    }
}

function saveConfig() {
    try {
        fs.writeFileSync(configPath, JSON.stringify(config, null, 2));
    } catch (e) {
        console.error("Failed to save config:", e);
    }
}

function initPuterSDK() {
    const token = config.puterToken || process.env.PUTER_AUTH_TOKEN || '';
    if (token) {
        try {
            puter = init(token);
            console.log("Puter SDK initialized with token.");
        } catch (e) {
            console.error("Error initializing Puter SDK:", e);
        }
    }
}

function sendSettingsToBackend() {
    if (pythonProcess && !pythonProcess.killed) {
        const payload = {
            command: "update_settings",
            loopback_vol: config.loopback_vol,
            mic_vol: config.mic_vol,
            mic_enabled: config.mic_enabled,
            mic_device_index: config.mic_device_index,
            source_lang: config.source_lang
        };
        pythonProcess.stdin.write(JSON.stringify(payload) + "\n");
        console.log("Sent settings to backend:", payload);
    }
}

function spawnBackend() {
    const backendPath = isDev 
        ? path.join(__dirname, '..', 'backend', 'main.py')
        : path.join(process.resourcesPath, 'backend', 'whisper-backend.exe');
        
    const spawnArgs = isDev ? [backendPath] : [];
    const command = isDev ? 'python' : backendPath;

    console.log(`Spawning backend: ${command} ${spawnArgs.join(' ')}`);

    pythonProcess = child_process.spawn(command, spawnArgs, {
        stdio: ['pipe', 'pipe', 'inherit'],
        windowsHide: true,
        env: {
            ...process.env,
            HF_HOME: path.join(app.getPath('userData'), 'models')
        }
    });

    const rl = readline.createInterface({ input: pythonProcess.stdout });
    rl.on('line', (line) => {
        try {
            const data = JSON.parse(line);
            if (data.type === 'transcription') {
                handleTranscript(data.text);
            } else if (data.type === 'status') {
                latestStatus = data;
                if (data.devices) {
                    latestDevices = data.devices;
                }
                // Forward to both windows
                settingsWindow?.webContents.send('backend-status', { ...latestStatus, devices: latestDevices });
                overlayWindow?.webContents.send('backend-status', { ...latestStatus, devices: latestDevices });
            }
        } catch (e) {
            console.error("Failed parsing line from backend stdout:", line, e);
        }
    });

    pythonProcess.on('error', (err) => {
        console.error("Failed to start python backend process:", err);
        const statusErr = { type: "status", state: "error", message: `Failed to start backend: ${err.message}` };
        settingsWindow?.webContents.send('backend-status', statusErr);
        overlayWindow?.webContents.send('backend-status', statusErr);
    });

    pythonProcess.on('exit', (code, signal) => {
        console.log(`Backend process exited with code ${code} and signal ${signal}`);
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
    
    if (!puter || !puter.auth.isSignedIn()) {
        console.log("Skipping translation: Puter SDK not authenticated.");
        overlayWindow?.webContents.send('auth-required');
        settingsWindow?.webContents.send('auth-required');
        return;
    }

    isTranslating = true;
    const text = translationQueue.shift();
    const target = config.target_lang || "English";
    
    puter.ai.chat(
        `Translate this spoken text into ${target}. Output ONLY the direct translation, no quotes or notes. Spoken text: "${text}"`,
        { model: "gpt-4o-mini" }
    ).then((res) => {
        const translatedText = typeof res === 'string' ? res.trim() : (res.message?.content?.toString() || '').trim();
        overlayWindow?.webContents.send('display-caption', {
            original: text,
            translated: translatedText
        });
    }).catch(err => {
        console.error("Puter translation error:", err);
        overlayWindow?.webContents.send('display-caption', {
            original: text,
            translated: `[Translation Error] ${text}`
        });
    }).finally(() => {
        isTranslating = false;
        // Check queue for next items
        setTimeout(processQueue, 50);
    });
}

function createOverlayWindow() {
    overlayWindow = new BrowserWindow({
        width: 800,
        height: 200,
        x: 100,
        y: 100,
        transparent: true,
        frame: false,
        alwaysOnTop: true,
        skipTaskbar: true,
        webPreferences: {
            preload: path.join(__dirname, 'preload.js'),
            contextIsolation: true,
            nodeIntegration: false
        }
    });
    
    overlayWindow.loadFile(path.join(__dirname, 'overlay.html'));
    
    // Apply initial layout click-through mode
    applyOverlayClickThrough();
}

function applyOverlayClickThrough() {
    if (overlayWindow) {
        const isEdit = !!config.isLayoutEditMode;
        if (isEdit) {
            overlayWindow.setIgnoreMouseEvents(false);
            overlayWindow.webContents.send('toggle-layout-mode', true);
        } else {
            overlayWindow.setIgnoreMouseEvents(true, { forward: true });
            overlayWindow.webContents.send('toggle-layout-mode', false);
        }
    }
}

function createSettingsWindow() {
    if (settingsWindow) {
        settingsWindow.show();
        settingsWindow.focus();
        return;
    }

    settingsWindow = new BrowserWindow({
        width: 500,
        height: 600,
        frame: true,
        title: "MyTranslator Settings",
        webPreferences: {
            preload: path.join(__dirname, 'preload.js'),
            contextIsolation: true,
            nodeIntegration: false
        }
    });

    settingsWindow.loadFile(path.join(__dirname, 'settings.html'));

    settingsWindow.on('closed', () => {
        settingsWindow = null;
    });
}

// Setup IPC handlers
ipcMain.handle('get-settings', () => {
    return {
        ...config,
        authStatus: (puter && puter.auth.isSignedIn()) ? 'connected' : 'disconnected'
    };
});

ipcMain.on('update-settings', (event, newSettings) => {
    config = { ...config, ...newSettings };
    saveConfig();
    
    // Propagate backend changes
    sendSettingsToBackend();
    
    // If edit mode toggled, apply immediately to overlay
    applyOverlayClickThrough();
    
    // Echo updated settings back to windows to keep them synced
    settingsWindow?.webContents.send('settings-updated', config);
    overlayWindow?.webContents.send('settings-updated', config);
});

ipcMain.on('authenticate-puter', async (event) => {
    console.log("Triggering Puter.js OAuth browser authentication...");
    
    // 2 minutes timeout (120,000 ms)
    const authTimeout = setTimeout(() => {
        console.error("Puter authentication timed out after 2 minutes.");
        settingsWindow?.webContents.send('auth-error', "Authentication timed out. Please try again.");
        overlayWindow?.webContents.send('auth-error', "Authentication timed out. Please try again.");
    }, 120000);

    try {
        const token = await getAuthToken();
        clearTimeout(authTimeout);
        if (token) {
            config.puterToken = token;
            saveConfig();
            initPuterSDK();
            
            event.reply('auth-success');
            settingsWindow?.webContents.send('auth-success');
            overlayWindow?.webContents.send('auth-success');
            
            // Resume any queued items
            processQueue();
        } else {
            settingsWindow?.webContents.send('auth-error', "No authentication token was returned.");
            overlayWindow?.webContents.send('auth-error', "No authentication token was returned.");
        }
    } catch (err) {
        clearTimeout(authTimeout);
        console.error("Puter Auth Error:", err);
        const errMsg = err && err.message ? err.message : String(err);
        settingsWindow?.webContents.send('auth-error', errMsg);
        overlayWindow?.webContents.send('auth-error', errMsg);
    }
});

ipcMain.on('window-action', (event, action) => {
    if (action === 'close-settings') {
        settingsWindow?.close();
    } else if (action === 'toggle-layout') {
        config.isLayoutEditMode = !config.isLayoutEditMode;
        saveConfig();
        applyOverlayClickThrough();
    }
});

// App lifecycle
app.on('ready', async () => {
    loadConfig();
    await loadPuter();
    initPuterSDK();
    createOverlayWindow();
    createSettingsWindow();
    spawnBackend();

    // Register global hotkeys for power-user accessibility
    // Ctrl+Shift+S to show settings dashboard
    globalShortcut.register('CommandOrControl+Shift+S', () => {
        createSettingsWindow();
    });

    // Ctrl+Shift+L to toggle Layout Edit Mode
    globalShortcut.register('CommandOrControl+Shift+L', () => {
        config.isLayoutEditMode = !config.isLayoutEditMode;
        saveConfig();
        applyOverlayClickThrough();
        
        // Notify Settings window of layout mode change
        settingsWindow?.webContents.send('layout-mode-changed', config.isLayoutEditMode);
    });

    // Send initial configuration to backend once it's up
    setTimeout(sendSettingsToBackend, 2000);
});

app.on('will-quit', () => {
    // Unregister hotkeys
    globalShortcut.unregisterAll();
});

app.on('before-quit', () => {
    if (pythonProcess) {
        pythonProcess.kill();
    }
});

app.on('window-all-closed', () => {
    if (process.platform !== 'darwin') {
        app.quit();
    }
});
