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

/*
 * Change-driven animations for the TV.
 *
 * The display re-renders whenever anything changes (even a score), so animations
 * must only play when *their* part changed. Elements opt in with:
 *   data-anim="name" data-anim-value="..."   -> gets .enter when the value changes
 *   data-anim-num                            -> numeric; also gets .up / .down, and
 *                                               doesn't animate on first page load
 */
const __anim = {};

function animateChanges(root) {
  (root || document).querySelectorAll("[data-anim]").forEach((el) => {
    const name = el.dataset.anim;
    const value = el.dataset.animValue ?? "";
    const prev = __anim[name];
    const numeric = el.hasAttribute("data-anim-num");
    if (prev === undefined) {
      if (!numeric) el.classList.add("enter");
    } else if (prev !== value) {
      el.classList.add("enter");
      if (numeric) el.classList.add(Number(value) > Number(prev) ? "up" : "down");
    }
    __anim[name] = value;
  });
  const winner = (root || document).querySelector(".tv-winner.enter");
  if (winner) confetti(winner);
}

// Lightweight CSS confetti (no library). Respects reduced-motion settings.
function confetti(container) {
  if (window.matchMedia("(prefers-reduced-motion: reduce)").matches) return;
  const colors = ["#f5c518", "#ffffff", "#5be39b", "#7fb2ff", "#ff6b6b", "#c792ea"];
  const layer = document.createElement("div");
  layer.className = "confetti";
  for (let i = 0; i < 120; i++) {
    const piece = document.createElement("i");
    piece.style.left = `${Math.random() * 100}%`;
    piece.style.background = colors[i % colors.length];
    piece.style.animationDelay = `${Math.random() * 1.5}s`;
    piece.style.animationDuration = `${2.8 + Math.random() * 2.5}s`;
    piece.style.transform = `rotate(${Math.random() * 360}deg)`;
    layer.appendChild(piece);
  }
  container.appendChild(layer);
}
