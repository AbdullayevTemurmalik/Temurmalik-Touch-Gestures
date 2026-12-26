/* Content script: seeks the active HTML5 <video> element precisely with a minimal toast. */
(() => {
  const api = typeof browser !== "undefined" ? browser : chrome;
  let toastEl = null;
  let toastTimer = null;

  function findBestVideo() {
    const videos = Array.from(document.querySelectorAll("video")).filter((v) => {
      const rect = v.getBoundingClientRect();
      return v.readyState > 0 && rect.width >= 100 && rect.height >= 60;
    });
    if (!videos.length) return null;

    // Prefer actively playing video, then largest visible video.
    videos.sort((a, b) => {
      const aPlaying = !a.paused && !a.ended ? 1 : 0;
      const bPlaying = !b.paused && !b.ended ? 1 : 0;
      if (aPlaying !== bPlaying) return bPlaying - aPlaying;
      const ar = a.getBoundingClientRect();
      const br = b.getBoundingClientRect();
      return br.width * br.height - ar.width * ar.height;
    });
    return videos[0];
  }

  function showToast(video, deltaSeconds) {
    const host = document.fullscreenElement || document.body;
    if (!host) return;
    if (!toastEl || !toastEl.isConnected) {
      toastEl = document.createElement("div");
      toastEl.id = "ttg-seek-toast";
      Object.assign(toastEl.style, {
        position: "fixed",
        top: "14%",
        left: "50%",
        transform: "translateX(-50%)",
        zIndex: "2147483647",
        padding: "8px 16px",
        borderRadius: "999px",
        background: "rgba(18, 22, 30, 0.82)",
        backdropFilter: "blur(10px)",
        color: "#f4f7fb",
        fontFamily: "system-ui, -apple-system, sans-serif",
        fontSize: "15px",
        fontWeight: "600",
        letterSpacing: "0.02em",
        border: "1px solid rgba(255, 255, 255, 0.16)",
        pointerEvents: "none",
        transition: "opacity 160ms ease",
        opacity: "0",
      });
      host.appendChild(toastEl);
    }

    const sec = Math.round(deltaSeconds);
    const arrow = sec >= 0 ? "▶▶" : "◀◀";
    const sign = sec >= 0 ? "+" : "";
    toastEl.textContent = `${arrow} ${sign}${sec}s`;
    toastEl.style.opacity = "1";

    clearTimeout(toastTimer);
    toastTimer = setTimeout(() => {
      if (toastEl) toastEl.style.opacity = "0";
    }, 650);
  }

  api.runtime.onMessage.addListener((msg, _sender, sendResponse) => {
    if (!msg || msg.type !== "ttg_seek") return false;
    const video = findBestVideo();
    if (!video) {
      sendResponse({ ok: false });
      return false;
    }

    const delta = Number(msg.deltaSeconds || 0);
    if (!Number.isFinite(delta) || delta === 0) {
      sendResponse({ ok: false });
      return false;
    }

    const duration = Number.isFinite(video.duration) && video.duration > 0 ? video.duration : Infinity;
    const nextTime = Math.max(0, Math.min(duration, video.currentTime + delta));
    try {
      video.currentTime = nextTime;
      showToast(video, delta);
      sendResponse({ ok: true, currentTime: nextTime });
    } catch {
      sendResponse({ ok: false });
    }
    return false;
  });
})();
