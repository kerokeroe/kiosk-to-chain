// Small UI behaviours on top of htmx. No game logic here: the server decides everything.
(() => {
  "use strict";
  const reducedMotion = () => window.matchMedia("(prefers-reduced-motion: reduce)").matches;

  // --- First-visit title screen --------------------------------------------------------
  const INTRO_KEY = "k2c-intro-seen";

  function closeIntro(intro, focusFirstStep) {
    intro.hidden = true;
    try { localStorage.setItem(INTRO_KEY, "1"); } catch (_) { /* private mode: show again next time */ }
    if (focusFirstStep) {
      const first = document.querySelector("form[hx-post='/actions/buy'] select");
      if (first) first.focus();
    }
  }

  function runCounter(el, ms) {
    if (reducedMotion()) { el.textContent = "100"; return; }
    const start = performance.now();
    const tick = (now) => {
      const value = Math.min(100, Math.round(((now - start) / ms) * 100));
      el.textContent = String(value).padStart(3, "0");
      if (value < 100) requestAnimationFrame(tick);
    };
    requestAnimationFrame(tick);
  }

  function setupIntro() {
    const intro = document.getElementById("intro");
    if (!intro) return;
    let seen = false;
    try { seen = localStorage.getItem(INTRO_KEY) === "1"; } catch (_) { seen = false; }
    if (seen) return;
    intro.hidden = false;
    runCounter(document.getElementById("intro-count"), 800); // 000 -> 100 in under a second
    document.getElementById("intro-start").addEventListener("click", () => closeIntro(intro, true));
    document.getElementById("intro-skip").addEventListener("click", () => closeIntro(intro, false));
    intro.addEventListener("keydown", (e) => { if (e.key === "Escape") closeIntro(intro, false); });
    document.getElementById("intro-start").focus();
  }

  document.addEventListener("DOMContentLoaded", setupIntro);
})();
