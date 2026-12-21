"use strict";
// Runs for every page but gives something only to the Connect page; main checks again.
const { contextBridge, ipcRenderer } = require("electron");
if (location.protocol === "file:") contextBridge.exposeInMainWorld("trove", { state: () => ipcRenderer.invoke("state"), connect: (address) => ipcRenderer.invoke("connect", String(address)) });
