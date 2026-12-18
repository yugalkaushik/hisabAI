// Shared behaviour for HisabAI pages: icons, toasts, count-up numbers and live events.

(function () {
  const reduceMotion = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
  const inr = new Intl.NumberFormat("en-IN");

  window.formatINR = (n) => (n < 0 ? "-₹" : "₹") + inr.format(Math.abs(Math.round(n)));

  function renderIcons() {
    if (window.lucide) window.lucide.createIcons({ attrs: { "stroke-width": 1.9 } });
  }

  window.renderIcons = renderIcons;
  document.addEventListener("DOMContentLoaded", renderIcons);
  document.addEventListener("htmx:afterSwap", renderIcons);
  document.addEventListener("htmx:afterSettle", renderIcons);

  document.addEventListener("alpine:init", () => {
    // Toasts: top of the phone screen, auto-hide after 3 s.
    Alpine.store("toasts", {
      items: [],
      show(text, tone = "neutral") {
        const id = Date.now() + Math.random();
        this.items.push({ id, text, tone });
        setTimeout(() => (this.items = this.items.filter((t) => t.id !== id)), 3000);
      },
    });

    // Count a rupee amount to its target. With a key, it counts from the value shown last
    // time, so a balance that changed counts up or down instead of starting from zero.
    Alpine.data("countUp", (target, key = null) => {
      const storeKey = key ? "cu:" + key : null;
      const saved = storeKey ? sessionStorage.getItem(storeKey) : null;
      const from = saved === null ? 0 : Number(saved);
      if (storeKey) sessionStorage.setItem(storeKey, String(target));
      return {
        shown: window.formatINR(reduceMotion ? target : from),
        init() {
          if (reduceMotion || from === target) {
            this.shown = window.formatINR(target);
            return;
          }
          const start = performance.now();
          const duration = 700;
          const step = (now) => {
            const t = Math.min(1, (now - start) / duration);
            const eased = 1 - Math.pow(1 - t, 3);
            this.shown = window.formatINR(from + (target - from) * eased);
            if (t < 1) requestAnimationFrame(step);
          };
          requestAnimationFrame(step);
          // Browsers pause animation frames in hidden tabs and frames: always land on the real number.
          setTimeout(() => (this.shown = window.formatINR(target)), duration + 150);
        },
      };
    });
  });

  document.addEventListener("alpine:init", () => {
    // Tonight's batch card. "Dekh ke bhejo" lets the shopkeeper switch people off before sending.
    // The count and total shown here are display only: the server works out what is sent.
    Alpine.data("batchCard", (ids, amounts) => ({
      review: false,
      excluded: [],
      on(id) {
        return !this.excluded.includes(id);
      },
      toggle(id) {
        this.excluded = this.on(id) ? [...this.excluded, id] : this.excluded.filter((x) => x !== id);
      },
      get count() {
        return ids.filter((id) => this.on(id)).length;
      },
      get total() {
        return ids.reduce((sum, id, i) => (this.on(id) ? sum + amounts[i] : sum), 0);
      },
    }));
  });

  document.addEventListener("alpine:init", () => {
    // Scan result table. The totals here are display only: the server saves what is sent.
    Alpine.data("scanTable", (rows) => ({
      rows,
      get chosen() {
        return this.rows.filter((r) => r.include);
      },
      get count() {
        return this.chosen.length;
      },
      get udhaar() {
        return this.chosen.filter((r) => r.kind === "UDHAAR").reduce((s, r) => s + (Number(r.amount) || 0), 0);
      },
      get jama() {
        return this.chosen.filter((r) => r.kind === "PAYMENT").reduce((s, r) => s + (Number(r.amount) || 0), 0);
      },
    }));
  });

  window.toast = (text, tone) => window.Alpine && Alpine.store("toasts") && Alpine.store("toasts").show(text, tone);

  // Server can send HX-Trigger: {"toast": "message"}
  document.addEventListener("toast", (e) => {
    const detail = e.detail;
    const text = typeof detail === "string" ? detail : detail && (detail.value || detail.text);
    if (text) window.toast(text, detail && detail.tone);
  });

  // Rows whose balance changed since the last render get a short sky flash.
  function flashChangedRows() {
    document.querySelectorAll("[data-balance-key]").forEach((el) => {
      const key = "row:" + el.dataset.balanceKey;
      const prev = sessionStorage.getItem(key);
      if (prev !== null && prev !== el.dataset.balance) {
        el.classList.remove("flash");
        void el.offsetWidth;
        el.classList.add("flash");
      }
      sessionStorage.setItem(key, el.dataset.balance);
    });
  }
  document.addEventListener("DOMContentLoaded", flashChangedRows);
  document.addEventListener("htmx:afterSettle", flashChangedRows);

  // ---------- Live events ----------
  // Inside the demo stage, the stage forwards its one SSE stream with postMessage.
  // A page opened on its own connects to /events directly.
  function dispatch(ev) {
    if (ev && ev.type) document.dispatchEvent(new CustomEvent("hisab:event", { detail: ev }));
  }

  window.onHisabEvent = (types, fn) =>
    document.addEventListener("hisab:event", (e) => {
      if (types.includes(e.detail.type)) fn(e.detail.data || {}, e.detail.type);
    });

  document.addEventListener("DOMContentLoaded", () => {
    if (document.body.dataset.events === "off") return; // the stage manages its own stream
    if (window.top !== window) {
      window.addEventListener("message", (e) => {
        if (e.origin === location.origin && e.data && e.data.hisab) dispatch(e.data.event);
      });
    } else if (window.EventSource) {
      const es = new EventSource("/events");
      es.onmessage = (m) => {
        try {
          dispatch(JSON.parse(m.data));
        } catch (_) {
          /* ignore malformed events */
        }
      };
    }
  });

  // Re-fetch the current screen and swap it in, keeping the scroll position.
  let refreshTimer = null;
  window.refreshScreen = () => {
    clearTimeout(refreshTimer);
    refreshTimer = setTimeout(() => {
      const main = document.getElementById("screen");
      if (!main || !window.htmx) return;
      if (main.querySelector("[data-keep-edits]")) return; // a form with unsaved edits stays as it is
      const top = main.scrollTop;
      htmx
        .ajax("GET", location.pathname + location.search, { target: "#screen", select: "#screen", swap: "outerHTML" })
        .then(() => {
          const fresh = document.getElementById("screen");
          if (fresh) fresh.scrollTop = top;
        });
    }, 150);
  };
})();
