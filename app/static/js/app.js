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

  // --- Animate what an action changed -------------------------------------------------
  // Before htmx replaces the game body we remember the old numbers, bar widths and the
  // newest event; after the swap we animate from the old state to the new one.
  const NNBSP = "\u202f", NBSP = "\u00a0";
  function format(value, kind) {
    if (kind === "day") return String(Math.round(value)).padStart(3, "0");
    if (kind === "units") return `${Math.round(value)} шт.`;
    const sign = value < 0 ? "−" : (kind === "signed" && value > 0 ? "+" : "");
    const abs = Math.abs(Math.round(value));
    const whole = String(Math.floor(abs / 100)).replace(/\B(?=(\d{3})+(?!\d))/g, NNBSP);
    return `${sign}${whole},${String(abs % 100).padStart(2, "0")}${NBSP}₽`;
  }

  let before = null;
  function snapshot(root) {
    const counts = {}, bars = {};
    root.querySelectorAll("[data-key]").forEach((el) => { counts[el.dataset.key] = Number(el.dataset.count); });
    root.querySelectorAll("[data-bar]").forEach((el) => { bars[el.dataset.bar] = el.style.width; });
    const ids = [...root.querySelectorAll(".feed [data-id]")].map((el) => Number(el.dataset.id));
    return { counts, bars, lastEvent: ids.length ? Math.max(...ids) : 0 };
  }

  function countUp(el, from, to, ms) {
    const kind = el.dataset.format, start = performance.now();
    el.textContent = format(from, kind); // no flash of the final value before the first frame
    const step = (now) => {
      const t = Math.min(1, (now - start) / ms), eased = 1 - Math.pow(1 - t, 3);
      el.textContent = format(t < 1 ? from + (to - from) * eased : to, kind);
      if (t < 1) requestAnimationFrame(step);
    };
    requestAnimationFrame(step);
  }

  function animateChanges(root, old) {
    if (reducedMotion()) return;
    root.querySelectorAll("[data-key]").forEach((el) => {
      const from = old.counts[el.dataset.key], to = Number(el.dataset.count);
      if (from !== undefined && from !== to) countUp(el, from, to, 700);
    });
    root.querySelectorAll("[data-bar]").forEach((el) => {
      const target = el.style.width, from = old.bars[el.dataset.bar] ?? "0%";
      if (from === target) return;
      el.style.transition = "none";
      el.style.width = from;
      void el.offsetWidth; // apply the old width before transitioning to the new one
      el.style.transition = "";
      el.style.width = target;
    });
    root.querySelectorAll(".feed [data-id]").forEach((el) => {
      if (Number(el.dataset.id) > old.lastEvent) el.classList.add("is-new");
    });
  }

  // --- Toast: success messages and the day receipt leave by themselves ----------------
  // Errors stay until closed: the player has to read what went wrong. One module-level
  // timer, because morphing keeps the same toast element between actions.
  const TOAST_MS = 4000;
  let toastTimer;
  const okToast = () => document.querySelector(".toast.flash-ok");
  function leaveToast() {
    const toast = okToast();
    if (!toast) return;
    if (reducedMotion()) { toast.remove(); return; }
    toast.classList.add("is-leaving");
    toast.addEventListener("animationend", () => { if (toast.classList.contains("is-leaving")) toast.remove(); }, { once: true });
  }
  function armToast() {
    clearTimeout(toastTimer);
    if (okToast()) toastTimer = setTimeout(leaveToast, TOAST_MS);
  }
  document.addEventListener("mouseover", (e) => { if (e.target.closest && e.target.closest(".toast.flash-ok")) clearTimeout(toastTimer); });
  document.addEventListener("mouseout", (e) => { if (e.target.closest && e.target.closest(".toast.flash-ok")) armToast(); });

  document.addEventListener("htmx:beforeSwap", (e) => {
    if (e.detail.target && e.detail.target.id === "game-body") before = snapshot(e.detail.target);
  });
  // afterSwap, not afterSettle: with a View Transition the settle comes later and the
  // new numbers would flash for a moment before counting from the old ones.
  document.addEventListener("htmx:afterSwap", (e) => {
    const body = document.getElementById("game-body");
    if (!body || e.detail.target !== body) return;
    if (before) animateChanges(body, before);
    before = null;
    armToast();
  });

  // --- Keyboard: Space or -> closes the day -------------------------------------------
  const TYPING = "input, select, textarea, [contenteditable='true']";
  const ACTIVATES_ON_SPACE = "button, a[href], summary, [role='button']";
  document.addEventListener("keydown", (e) => {
    if (e.key !== " " && e.key !== "ArrowRight") return;
    if (e.ctrlKey || e.altKey || e.metaKey || e.shiftKey || e.repeat) return;
    const target = e.target instanceof Element ? e.target : null;
    if (target && target.closest(TYPING)) return; // typing a number, moving a cursor
    if (e.key === " " && target && target.closest(ACTIVATES_ON_SPACE)) return; // Space presses that control
    const intro = document.getElementById("intro");
    if (intro && !intro.hidden) return;
    const form = document.querySelector("form[hx-post='/actions/next-day']");
    if (!form || form.classList.contains("htmx-request")) return; // one day at a time
    e.preventDefault(); // no page scroll on Space
    form.requestSubmit();
  });

  document.addEventListener("DOMContentLoaded", () => {
    setupIntro();
    // Bars fill from zero once, on page load.
    const body = document.getElementById("game-body");
    if (body) animateChanges(body, { counts: {}, bars: {}, lastEvent: Infinity });
  });
})();
