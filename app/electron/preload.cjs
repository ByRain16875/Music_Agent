const { contextBridge, ipcRenderer } = require('electron')

contextBridge.exposeInMainWorld('desktop', {
  platform: process.platform,
  workspace: (action, attempt) => ipcRenderer.invoke('music:workspace', action, attempt),
  music: (token, request) => ipcRenderer.invoke('music:account', token, request),
})
