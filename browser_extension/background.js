/* Background bridge: Native Messaging <-> active tab HTML5 <video> seek. */
const HOST_NAME = "com.temurmalik.touchgestures";
const api = typeof browser !== "undefined" ? browser : chrome;

let port = null;
let reconnectTimer = null;

function scheduleReconnect(delayMs = 3000) {
  if (reconnectTimer) return;
  reconnectTimer = setTimeout(() => {
    reconnectTimer = null;
    connectNative();
  }, delayMs);
}

function connectNative() {
  if (port) return;
  try {
    port = api.runtime.connectNative(HOST_NAME);
  } catch (err) {
    console.warn("[TTG] connectNative failed:", err);
    port = null;
    scheduleReconnect(5000);
    return;
  }

  port.onMessage.addListener((msg) => {
    if (!msg || typeof msg !== "object") return;
    if (msg.command === "seek" && typeof msg.delta_seconds === "number") {
      dispatchSeek(msg.delta_seconds);
    }
  });

  port.onDisconnect.addListener(() => {
    const lastErr = api.runtime.lastError;
    if (lastErr) {
      console.warn("[TTG] Native host disconnected:", lastErr.message);
    }
    port = null;
    scheduleReconnect(4000);
  });
}

async function queryTabs(queryInfo) {
  return new Promise((resolve) => {
    try {
      const maybePromise = api.tabs.query(queryInfo, (tabs) => resolve(tabs || []));
      if (maybePromise && typeof maybePromise.then === "function") {
        maybePromise.then((tabs) => resolve(tabs || [])).catch(() => resolve([]));
      }
    } catch {
      resolve([]);
    }
  });
}

function sendSeekToTab(tabId, deltaSeconds) {
  return new Promise((resolve) => {
    try {
      const payload = { type: "ttg_seek", deltaSeconds };
      const maybePromise = api.tabs.sendMessage(tabId, payload, (response) => {
        if (api.runtime.lastError) {
          resolve(false);
          return;
        }
        resolve(Boolean(response && response.ok));
      });
      if (maybePromise && typeof maybePromise.then === "function") {
        maybePromise.then((resp) => resolve(Boolean(resp && resp.ok))).catch(() => resolve(false));
      }
    } catch {
      resolve(false);
    }
  });
}

async function dispatchSeek(deltaSeconds) {
  // Priority: active tab in current window -> audible tab -> any YouTube/video tab.
  const activeTabs = await queryTabs({ active: true, currentWindow: true });
  for (const tab of activeTabs) {
    if (tab.id && (await sendSeekToTab(tab.id, deltaSeconds))) {
      return;
    }
  }

  const audibleTabs = await queryTabs({ audible: true });
  for (const tab of audibleTabs) {
    if (tab.id && (await sendSeekToTab(tab.id, deltaSeconds))) {
      return;
    }
  }

  const allActive = await queryTabs({ active: true });
  for (const tab of allActive) {
    if (tab.id && (await sendSeekToTab(tab.id, deltaSeconds))) {
      return;
    }
  }
}

connectNative();
