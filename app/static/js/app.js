// Small UI behaviours on top of htmx. No game logic here: the server decides everything.
(() => {
  "use strict";
  const reducedMotion = () => window.matchMedia("(prefers-reduced-motion: reduce)").matches;
  // Weak devices get a lighter background (fewer walkers): few cores or data saver on.
  if ((navigator.hardwareConcurrency || 8) <= 4 || (navigator.connection && navigator.connection.saveData)) {
    document.documentElement.classList.add("lite");
  }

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
    if (kind === "int") return String(Math.round(value));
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
    // Cascade items already on screen: after the morph they must not play their entrance again.
    const seen = new Set([...root.querySelectorAll(".cascade-item[id]")].map((el) => el.id));
    // FLIP "First": where each visible row stands before the swap.
    const rects = new Map();
    root.querySelectorAll(".cascade-item[id]").forEach((el) => {
      const r = el.getBoundingClientRect();
      if (r.height && r.bottom > 0 && r.top < window.innerHeight) rects.set(el.id, r);
    });
    // Walkers keep their stride: a morph may restart their CSS animation, so remember the phase.
    const walk = [...root.querySelectorAll(".walker")].map((el) => {
      const a = el.getAnimations()[0];
      return a ? a.currentTime : null;
    });
    return { counts, bars, lastEvent: ids.length ? Math.max(...ids) : 0, stage: root.dataset.stage, seen, rects, walk, at: performance.now() };
  }

  // Motion tokens live in CSS (:root --dur-*); JS reads them so both stay in step.
  const cssMs = (name, fallback) => {
    const v = parseFloat(getComputedStyle(document.documentElement).getPropertyValue(name));
    return Number.isFinite(v) ? v : fallback;
  };
  // FLIP: rows that stayed but moved (a row added above, one filtered out) slide from their
  // old place instead of jumping. Only transform is animated; a click finishes it at once.
  const flips = new Set();
  function flipRows(root, rects) {
    if (!rects || !rects.size || reducedMotion()) return;
    const ms = cssMs("--dur-normal", 280);
    root.querySelectorAll(".cascade-item[id]").forEach((el) => {
      const was = rects.get(el.id);
      if (!was) return;
      const now = el.getBoundingClientRect();
      const dx = was.left - now.left, dy = was.top - now.top;
      if (Math.abs(dx) < 1 && Math.abs(dy) < 1) return;
      const anim = el.animate(
        [{ transform: `translate(${dx}px, ${dy}px)` }, { transform: "none" }],
        { duration: ms, easing: "cubic-bezier(0.22, 1, 0.36, 1)" },
      );
      flips.add(anim);
      anim.finished.then(() => flips.delete(anim), () => flips.delete(anim));
    });
  }
  // Any click skips motion in progress: row slides, the receipt being printed, the night over the shop.
  document.addEventListener("pointerdown", () => {
    flips.forEach((a) => a.finish());
    document.querySelectorAll(".receipt").forEach((el) => el.getAnimations().forEach((a) => a.finish()));
    document.querySelectorAll(".dusk").forEach((el) => el.remove());
  }, true);

  // ease-out quint: close to cubic-bezier(0.22, 1, 0.36, 1), the --ease-out curve.
  const easeOut = (t) => 1 - Math.pow(1 - t, 5);

  function countUp(el, from, to, ms = cssMs("--dur-count", 700)) {
    const kind = el.dataset.format, start = performance.now();
    el.textContent = format(from, kind); // no flash of the final value before the first frame
    const step = (now) => {
      const t = Math.min(1, (now - start) / ms), eased = easeOut(t);
      el.textContent = format(t < 1 ? from + (to - from) * eased : to, kind);
      if (t < 1) requestAnimationFrame(step);
    };
    requestAnimationFrame(step);
  }

  function animateChanges(root, old) {
    if (reducedMotion()) return;
    root.querySelectorAll("[data-key]").forEach((el) => {
      const from = old.counts[el.dataset.key], to = Number(el.dataset.count);
      if (from !== undefined && from !== to) countUp(el, from, to);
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

  // --- Parallax over an outlet (desktop with a mouse; CSS does the moving) ---------------
  const PARALLAX = "(hover: hover) and (pointer: fine) and (min-width: 900px)";
  let parallaxFrame = 0;
  document.addEventListener("pointermove", (e) => {
    if (parallaxFrame || reducedMotion() || !window.matchMedia(PARALLAX).matches) return;
    const outlet = e.target.closest && e.target.closest(".outlet");
    if (!outlet) return;
    parallaxFrame = requestAnimationFrame(() => {
      parallaxFrame = 0;
      const r = outlet.getBoundingClientRect();
      const clamp = (v) => Math.max(-1, Math.min(1, v));
      outlet.style.setProperty("--px", clamp(((e.clientX - r.left) / r.width) * 2 - 1).toFixed(3));
      outlet.style.setProperty("--py", clamp(((e.clientY - r.top) / r.height) * 2 - 1).toFixed(3));
    });
  }, { passive: true });
  document.addEventListener("pointerout", (e) => {
    const outlet = e.target.closest && e.target.closest(".outlet");
    if (outlet && !outlet.contains(e.relatedTarget)) { outlet.style.removeProperty("--px"); outlet.style.removeProperty("--py"); }
  });

  // --- Night falls and lifts over each outlet when a day closes ------------------------
  function nightfall(root) {
    root.querySelectorAll(".outlet").forEach((outlet) => {
      const dusk = document.createElement("div");
      dusk.className = "dusk";
      dusk.setAttribute("aria-hidden", "true");
      const moon = document.createElement("span");
      moon.className = "dusk-moon";
      moon.textContent = "🌙";
      dusk.append(moon);
      outlet.prepend(dusk); // first child: the truck and cash floats spawned later paint above it
      dusk.addEventListener("animationend", (e) => { if (e.target === dusk) dusk.remove(); });
    });
  }

  // --- The scene plays the closed day ----------------------------------------------
  // The server marks shelves with what happened today (data-sold, data-auto, data-out) and
  // outlets with the till takings (data-revenue). Order: customers buy, the till rings,
  // an empty shelf blinks red, then the evening truck brings the auto-order.
  const TRUCK_ARRIVES_MS = 900;
  function spawn(parent, cls, text, ms) {
    const el = document.createElement("span");
    el.className = cls;
    el.textContent = text;
    el.setAttribute("aria-hidden", "true");
    parent.append(el);
    setTimeout(() => el.remove(), ms);
    return el;
  }

  function playScene(root) {
    root.querySelectorAll(".outlet").forEach((outlet) => {
      const revenue = Number(outlet.dataset.revenue || 0);
      if (revenue > 0) {
        // Inside the head, not the cash span: the count-up rewrites the span's text.
        const cash = outlet.querySelector(".outlet-cash");
        spawn(cash.parentElement, "cash-float", format(revenue, "signed"), 1400).style.right = `${cash.offsetWidth + 10}px`;
      }
      let truck = false;
      outlet.querySelectorAll(".shelf[data-sold]").forEach((shelf) => {
        const sold = Number(shelf.dataset.sold), auto = Number(shelf.dataset.auto);
        const goods = shelf.querySelector(".shelf-goods");
        if (sold > 0) spawn(goods, "sold-ghost", shelf.dataset.emoji.repeat(Math.min(sold, 8)), 900);
        if (shelf.hasAttribute("data-out")) shelf.classList.add("is-out");
        if (auto > 0) {
          truck = true;
          goods.classList.add("is-waiting"); // the delivered goods appear when the truck arrives
          setTimeout(() => { goods.classList.remove("is-waiting"); shelf.classList.add("is-restocked"); }, TRUCK_ARRIVES_MS);
        }
        setTimeout(() => shelf.classList.remove("is-out", "is-restocked"), 2000);
      });
      if (truck) spawn(outlet, "truck", "🚚", 1600);
    });
  }

  function celebrateStage(root, stage = root.dataset.stage) {
    const card = root.querySelector(`[data-stage-card="${stage}"]`);
    if (card) {
      card.classList.add("is-reached");
      setTimeout(() => card.classList.remove("is-reached"), 1600);
    }
    const layer = document.createElement("div");
    layer.className = "confetti";
    layer.setAttribute("aria-hidden", "true");
    for (let i = 0; i < 36; i++) {
      const bit = document.createElement("i");
      bit.style.left = `${Math.random() * 100}%`;
      bit.style.animationDelay = `${Math.random() * 0.4}s`;
      bit.style.setProperty("--drift", `${(Math.random() - 0.5) * 160}px`);
      layer.append(bit);
    }
    document.body.append(layer);
    setTimeout(() => layer.remove(), 2400);
  }

  // --- "Simulate 30 days" replays day by day ----------------------------------------
  // The server already ran every day; #sim-frames holds the KPI after each one. We show
  // them at ~0.1 s per day, then reveal the summary and the message. Esc or any new
  // action jumps to the end.
  const FRAME_MS = 100;
  let stopReplay = null;

  function replay(root, frames, old) {
    const total = frames.length * FRAME_MS;
    const el = (key) => root.querySelector(`[data-key="${key}"]`);
    const driven = { day: (f) => f.day + 1, cash: (f) => f.cash, revenue: (f) => f.revenue, result: (f) => f.result };
    const tills = root.querySelectorAll(".outlet-cash");
    if (tills.length === 1) driven[tills[0].dataset.key] = (f) => f.cash; // one outlet: its till is the whole cash
    const pending = [root.querySelector(".summary"), root.querySelector(".toast")].filter(Boolean);
    pending.forEach((n) => n.classList.add("is-pending"));

    // Everything the frames do not cover counts up over the whole replay.
    root.querySelectorAll("[data-key]").forEach((n) => {
      const from = old.counts[n.dataset.key], to = Number(n.dataset.count);
      if (!(n.dataset.key in driven) && from !== undefined && from !== to) countUp(n, from, to, total);
    });
    // Goal bars follow the frames: the goal of the stage the replay is in, filled to that day.
    const goals = [...root.querySelectorAll("[data-goal-from]")];
    const goalsFinal = goals.map((g) => ({
      hidden: g.hidden,
      now: [...g.querySelectorAll("[data-goal-now]")].map((n) => n.textContent),
      bars: [...g.querySelectorAll("[data-goal-bar]")].map((n) => [n.style.width, n.className, n.parentElement.getAttribute("aria-valuenow")]),
    }));
    root.querySelectorAll("[data-bar]").forEach((n) => { n.style.transition = `width ${FRAME_MS}ms linear`; });
    const showGoal = (stage, f) => {
      goals.forEach((g) => {
        g.hidden = g.dataset.goalFrom !== stage;
        if (g.hidden) return;
        // While a goal is open the game has one outlet, so its cash is the whole cash.
        for (const key of ["revenue", "cash"]) {
          const now = f[key], need = Number(g.dataset[key === "revenue" ? "needRevenue" : "needCash"]);
          const pct = Math.max(0, Math.min(100, need ? (now / need) * 100 : 100));
          g.querySelector(`[data-goal-now="${key}"]`).textContent = format(now, "rub");
          const bar = g.querySelector(`[data-goal-bar="${key}"]`);
          bar.style.width = `${pct.toFixed(0)}%`;
          bar.classList.toggle("bar-done", now >= need);
          bar.parentElement.setAttribute("aria-valuenow", String(Math.round(pct)));
        }
      });
    };

    // Show the stage the run started from, and move it on the day the frame says.
    const cards = [...root.querySelectorAll("[data-stage-card]")];
    const stages = cards.map((n) => n.dataset.stageCard);
    const pill = root.querySelector("#stage-pill");
    const final = { cards: cards.map((n) => n.className), pill: pill && [pill.className, pill.textContent] };
    const showStage = (at) => {
      cards.forEach((n, k) => { n.classList.toggle("done", k < at); n.classList.toggle("current", k === at); });
      if (pill) { pill.className = `pill stage-${stages[at]}`; pill.textContent = cards[at].querySelector(".stage-name").textContent; }
    };
    let stageAt = stages.indexOf(old.stage);
    if (stageAt >= 0) showStage(stageAt);
    if (stageAt >= 0) showGoal(stages[stageAt], { revenue: old.counts.revenue ?? 0, cash: old.counts.cash ?? 0 });
    const player = document.createElement("div");
    player.className = "sim-player";
    player.setAttribute("role", "status");
    player.innerHTML = '<span>⏩ СИМУЛЯЦИЯ</span> <b></b> <button type="button">Пропустить</button>';
    document.body.append(player);
    const counter = player.querySelector("b");

    let i = 0;
    const show = (f) => {
      // Same number as the day pill: the day the game is on after closing f.day.
      counter.textContent = `ДЕНЬ ${format(f.day + 1, "day")} · ${i + 1}/${frames.length}`;
      for (const [key, pick] of Object.entries(driven)) {
        const n = el(key);
        if (n) n.textContent = format(pick(f), n.dataset.format);
      }
      if (f.stage_up && stageAt + 1 < stages.length) {
        showStage(++stageAt);
        celebrateStage(root, stages[stageAt]);
      }
      showGoal(stages[stageAt], f);
    };
    const finish = () => {
      clearInterval(timer);
      stopReplay = null;
      for (const key of Object.keys(driven)) {
        const n = el(key);
        if (n) n.textContent = format(Number(n.dataset.count), n.dataset.format);
      }
      root.querySelectorAll("[data-bar]").forEach((n) => { n.style.transition = ""; });
      goals.forEach((g, k) => {
        const saved = goalsFinal[k];
        g.hidden = saved.hidden;
        g.querySelectorAll("[data-goal-now]").forEach((n, j) => { n.textContent = saved.now[j]; });
        g.querySelectorAll("[data-goal-bar]").forEach((n, j) => {
          [n.style.width, n.className] = saved.bars[j];
          n.parentElement.setAttribute("aria-valuenow", saved.bars[j][2]);
        });
      });
      cards.forEach((n, k) => { n.className = final.cards[k]; });
      if (pill) [pill.className, pill.textContent] = final.pill;
      pending.forEach((n) => n.classList.remove("is-pending"));
      player.remove();
      armToast();
    };
    player.querySelector("button").addEventListener("click", finish);
    const timer = setInterval(() => {
      if (i >= frames.length) { finish(); return; }
      show(frames[i]);
      i += 1;
    }, FRAME_MS);
    stopReplay = finish;
  }
  document.addEventListener("htmx:beforeRequest", () => { if (stopReplay) stopReplay(); });
  document.addEventListener("keydown", (e) => { if (e.key === "Escape" && stopReplay) stopReplay(); });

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
    placeReceipt();
    clearTimeout(toastTimer);
    if (okToast()) toastTimer = setTimeout(leaveToast, TOAST_MS);
  }
  // The day receipt sits top right but never over the stage strip and its progress bars:
  // just below them while they are on screen, pinned to the top once they scroll away.
  // Phones (<= 640px) show it full width at the bottom (CSS), so nothing to place.
  const RECEIPT_GAP = 12;
  function placeReceipt() {
    const receipt = document.querySelector(".toast-receipt");
    if (!receipt) return;
    if (window.matchMedia("(max-width: 640px)").matches) { receipt.style.removeProperty("--receipt-top"); return; }
    const stages = document.querySelector(".stages");
    const below = stages ? stages.getBoundingClientRect().bottom + RECEIPT_GAP : RECEIPT_GAP;
    receipt.style.setProperty("--receipt-top", `${Math.max(RECEIPT_GAP, below)}px`);
  }
  let placing = false;
  const placeSoon = () => {
    if (placing) return;
    placing = true;
    requestAnimationFrame(() => { placing = false; placeReceipt(); });
  };
  window.addEventListener("scroll", placeSoon, { passive: true });
  window.addEventListener("resize", placeSoon);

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
    const frames = body.querySelector("#sim-frames");
    if (frames && before && !reducedMotion()) {
      replay(body, JSON.parse(frames.textContent), before);
      before = null;
      return; // the toast is armed when the replay ends
    }
    if (before) {
      // Moving a node restarts its CSS animation; finish it at once for rows that were already there.
      body.querySelectorAll(".cascade-item[id]").forEach((el) => {
        if (before.seen.has(el.id)) el.getAnimations().forEach((a) => a.finish());
      });
      flipRows(body, before.rects);
      const gone = performance.now() - before.at;
      body.querySelectorAll(".walker").forEach((el, i) => {
        const a = el.getAnimations()[0], t = before.walk[i];
        if (a && t != null) a.currentTime = t + gone;
      });
      animateChanges(body, before);
      if (!reducedMotion()) {
        const day = body.querySelector("[data-key='day']");
        if (day && before.counts.day !== undefined && Number(day.dataset.count) > before.counts.day) nightfall(body);
        playScene(body);
        if (before.stage && before.stage !== body.dataset.stage) celebrateStage(body);
      }
    }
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
    if (stopReplay) { e.preventDefault(); return; } // let the replay finish (Esc skips it)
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
