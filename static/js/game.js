/* Shared helpers for the host and TV display screens. */

// One channel per game: the host announces changes, the display refreshes instantly.
// (Displays on other devices fall back to polling every second.)
function gameChannel(sessionId) {
  try { return new BroadcastChannel(`family-jeopardy-${sessionId}`); }
  catch (e) { return null; }
}

// Visual countdown. `started` and `serverNow` are ISO times from the server, so the
// countdown is right even if this computer's clock is a little off.
function countdown(started, seconds, serverNow) {
  const offset = Date.parse(serverNow) - Date.now();
  return {
    remaining: seconds,
    pct: 100,
    handle: null,
    init() {
      const tick = () => {
        const elapsed = (Date.now() + offset - Date.parse(started)) / 1000;
        this.remaining = Math.max(0, Math.ceil(seconds - elapsed));
        this.pct = Math.max(0, Math.min(100, 100 - (elapsed / seconds) * 100));
        if (this.remaining <= 0) clearInterval(this.handle);
      };
      tick();
      this.handle = setInterval(tick, 200);
    },
    destroy() { clearInterval(this.handle); },
  };
}

// Replay entrance animations only when the screen actually changes
// (not on every score update).
function animateOnChange(root) {
  const el = root.querySelector("[data-screen]") || root;
  const key = el.dataset.screen;
  if (key && key !== window.__lastScreen) {
    el.classList.add("enter");
    window.__lastScreen = key;
  }
}
