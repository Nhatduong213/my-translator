// src/main.js
const { app, BrowserWindow, ipcMain, globalShortcut, protocol } = require('electron');
const path = require('path');
const fs = require('fs');
const child_process = require('child_process');
const readline = require('readline');

let isDev = !app.isPackaged;
let pythonProcess = null;
let overlayWindow = null;
let settingsWindow = null;

// Đăng ký custom protocol trước khi app ready
protocol.registerSchemesAsPrivileged([
    { 
        scheme: 'app', 
        privileges: { 
            secure: true, 
            standard: true,
            supportFetchAPI: true 
        } 
    }
]);

// Global cache for latest status & devices
let latestStatus = { state: 'downloading_model', message: 'Loading models...' };
let latestDevices = [];

// Local config management
const configPath = path.join(app.getPath('userData'), 'config.json');
let config = {
    loopback_vol: 1.0,
    mic_vol: 0.0,
    mic_enabled: false,
    mic_device_name: null,
    loopback_device_name: null,
    source_lang: "auto",
    target_lang: "English",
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

function sendSettingsToBackend() {
    if (pythonProcess && !pythonProcess.killed) {
        const payload = {
            command: "update_settings",
            loopback_vol: config.loopback_vol,
            mic_vol: config.mic_vol,
            mic_enabled: config.mic_enabled,
            mic_device_name: config.mic_device_name,
            loopback_device: config.loopback_device_name,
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
                if (data.state === 'devices') {
                    settingsWindow?.webContents.send('device-list', data.devices);
                } else {
                    latestStatus = data;
                    settingsWindow?.webContents.send('backend-status', { ...latestStatus });
                    overlayWindow?.webContents.send('backend-status', { ...latestStatus });
                }
            }
        } catch (e) {
            console.error("Failed parsing line from backend stdout:", line, e);
        }
    });

    pythonProcess.stdout.on('data', (data) => {
        console.log('[PYTHON RAW OUTPUT]:', data.toString());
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
    
    // Forward directly to renderer for Puter AI translation
    overlayWindow?.webContents.send('translate-caption', {
        text: safeText,
        targetLang: config.target_lang || "English"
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
    
    overlayWindow.loadURL('app://my-translator/overlay.html');
    
    overlayWindow.webContents.on('console-message', (event, level, message) => {
        console.log('[OVERLAY CONSOLE]:', message);
    });
    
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

    settingsWindow.loadURL('app://my-translator/settings.html');
    
    settingsWindow.webContents.on('console-message', (event, level, message) => {
        console.log('[SETTINGS CONSOLE]:', message);
    });

    settingsWindow.on('closed', () => {
        settingsWindow = null;
        if (overlayWindow && !overlayWindow.isDestroyed()) {
            overlayWindow.close();
        }
    });
}

// Setup IPC handlers
ipcMain.handle('get-settings', () => {
    return config;
});

ipcMain.on('update-settings', (event, newSettings) => {
    if (newSettings.command === 'test_transcript') {
        console.log('Received test_transcript from settings. Forwarding to overlay.');
        handleTranscript(newSettings.text);
        return;
    }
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
app.on('ready', () => {
    // Serve file qua app:// thay vì file://
    protocol.registerFileProtocol('app', (request, callback) => {
        let urlPath = request.url.replace('app://my-translator/', '').replace('app://', '');
        // handle potential trailing slashes
        if (urlPath.endsWith('/')) {
            urlPath = urlPath.substring(0, urlPath.length - 1);
        }
        if (urlPath.startsWith('/')) {
            urlPath = urlPath.substring(1);
        }
        const filePath = path.join(__dirname, urlPath.replace(/\//g, path.sep));
        console.log('[PROTOCOL] Serving:', request.url, '->', filePath);
        callback({ path: filePath });
    });

    loadConfig();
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
    if (pythonProcess) {
        pythonProcess.kill();
    }
    app.quit();
});
