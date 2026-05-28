// src/preload.js
const { contextBridge, ipcRenderer } = require('electron');

contextBridge.exposeInMainWorld('electronAPI', {
    onDisplayCaption: (callback) => ipcRenderer.on('display-caption', (event, value) => callback(value)),
    onTranslateCaption: (callback) => ipcRenderer.on('translate-caption', (event, value) => callback(value)),
    onBackendStatus: (callback) => ipcRenderer.on('backend-status', (event, value) => callback(value)),
    onDeviceList: (callback) => ipcRenderer.on('device-list', (event, value) => callback(value)),
    onAuthRequired: (callback) => ipcRenderer.on('auth-required', (event, value) => callback(value)),
    onAuthSuccess: (callback) => ipcRenderer.on('auth-success', (event, value) => callback(value)),
    onAuthError: (callback) => ipcRenderer.on('auth-error', (event, message) => callback(message)),
    
    // Settings API
    updateSettings: (settings) => ipcRenderer.send('update-settings', settings),
    getSettings: () => ipcRenderer.invoke('get-settings'),
    
    // Layout and window controls
    windowAction: (action) => ipcRenderer.send('window-action', action),
    onToggleLayoutMode: (callback) => ipcRenderer.on('toggle-layout-mode', (event, isEditMode) => callback(isEditMode))
});
