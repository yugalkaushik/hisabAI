// Demo stage: one SSE stream for all panels, the Soundbox, fitting devices to the screen,
// and the demo controls drawer.

document.addEventListener("alpine:init", () => {
  // A tiny silent WAV, played on "Start demo" so the browser allows audio afterwards.
  const SILENT_WAV =
    "data:audio/wav;base64,UklGRiQAAABXQVZFZm10IBAAAAABAAEAQB8AAEAfAAABAAgAZGF0YQAAAAA=";
  const NATURAL_HEIGHT = 930; // device row height at scale 1 (measured 916) plus a small margin
  const WIDE_MIN = 1200;

  Alpine.data("stage", (init) => ({
    state: init.state,
    customer: init.customer,
    customers: init.customers, // [{id, name}]
    // #skip-start hides the overlay for screenshots only. Audio stays locked without a click.
    started: location.hash === "#skip-start",
    drawer: false,
    busy: false,
    wide: window.innerWidth >= WIDE_MIN,
    tab: "merchant",
    scale: 1,
    led: "Ready",
    ledSub: "",
    speaking: false,
    qr: { payer: init.state.sample_data ? "R KUMAR" : "", amount: init.state.sample_data ? 500 : "" },
    qrResult: "",
    qrError: false,
    batchResult: "",
    batchError: false,
    _speakTimer: null,
    _reloading: false,

    init() {
      this.fit();
      window.addEventListener("resize", () => this.fit());
      this.connect();
      this.$nextTick(() => this.$refs.startButton && this.$refs.startButton.focus());
    },

    fit() {
      this.wide = window.innerWidth >= WIDE_MIN;
      const available = window.innerHeight - (this.wide ? 80 : 124);
      this.scale = Math.max(0.45, Math.min(1, available / NATURAL_HEIGHT));
    },

    // ---------- Live events ----------
    connect() {
      const es = new EventSource("/events");
      es.onmessage = (m) => {
        let ev;
        try {
          ev = JSON.parse(m.data);
        } catch (_) {
          return;
        }
        this.handle(ev);
        this.forward(ev);
      };
    },

    forward(ev) {
      for (const id of ["merchant-frame", "customer-frame"]) {
        const frame = document.getElementById(id);
        if (frame && frame.contentWindow) frame.contentWindow.postMessage({ hisab: true, event: ev }, location.origin);
      }
    },

    handle(ev) {
      const d = ev.data || {};
      switch (ev.type) {
        case "soundbox.say":
          this.say(d);
          break;
        case "demo.time":
          this.state = { ...this.state, ...d };
          break;
        case "reminder.sent":
          // A batch sends many at once: batch.sent picks one phone to show instead.
          if (!d.batch_id && d.customer_id && d.customer_id !== this.customer) this.showCustomer(d.customer_id);
          break;
        case "customer.message":
          if (d.customer_id && d.customer_id !== this.customer) this.showCustomer(d.customer_id);
          break;
        case "batch.sent": {
          const ids = d.customer_ids || [];
          if (ids.length && !ids.includes(this.customer)) this.showCustomer(ids[0]);
          break;
        }
        case "customer.created":
          if (d.customer_id && !this.customers.some((c) => c.id === d.customer_id)) {
            this.customers.push({ id: d.customer_id, name: d.name });
            if (!this.customer) this.showCustomer(d.customer_id);
          }
          break;
        case "demo.reset":
          this.reloadStage();
          break;
      }
    },

    // ---------- Customer phone ----------
    loadCustomer() {
      const frame = document.getElementById("customer-frame");
      if (frame) frame.src = `/customer/${this.customer}/chat`;
      const url = new URL(location.href);
      url.searchParams.set("customer", this.customer);
      history.replaceState(null, "", url);
    },

    showCustomer(id) {
      if (this.customers.some((c) => c.id === id)) {
        this.customer = id;
        this.loadCustomer();
      } else {
        // A customer added during the demo: reload the stage so the picker lists them.
        location.href = `/?customer=${id}`;
      }
    },

    // ---------- Soundbox ----------
    say(d) {
      this.led = d.amount != null ? window.formatINR(d.amount) : d.display || "";
      this.ledSub = d.matched ? "khata update ho gaya" : "mila";
      this.speaking = true;
      clearTimeout(this._speakTimer);
      const done = () => {
        clearTimeout(this._speakTimer);
        this._speakTimer = setTimeout(() => (this.speaking = false), 300);
      };
      this._speakTimer = setTimeout(() => (this.speaking = false), 6000);

      if (!this.started) return done(); // audio is still locked: show it, stay silent
      if (d.audio_url) {
        const audio = new Audio(d.audio_url);
        audio.onended = done;
        audio.onerror = () => this.speakFallback(d.speak || d.display, done);
        audio.play().catch(() => this.speakFallback(d.speak || d.display, done));
      } else {
        this.speakFallback(d.speak || d.display, done);
      }
    },

    // Browser voice, used when there is no audio from Sarvam.
    speakFallback(text, done) {
      if (!("speechSynthesis" in window) || !text) return done();
      const utter = new SpeechSynthesisUtterance(text);
      utter.lang = "hi-IN";
      const voice = speechSynthesis.getVoices().find((v) => v.lang && v.lang.toLowerCase().startsWith("hi"));
      if (voice) utter.voice = voice;
      utter.onend = done;
      utter.onerror = done;
      speechSynthesis.cancel();
      speechSynthesis.speak(utter);
    },

    start() {
      try {
        const a = new Audio(SILENT_WAV);
        a.play().catch(() => {});
        const Ctx = window.AudioContext || window.webkitAudioContext;
        if (Ctx) new Ctx().resume();
        if ("speechSynthesis" in window) speechSynthesis.getVoices();
      } catch (_) {
        /* audio unlock is best effort */
      }
      this.started = true;
    },

    // ---------- Demo controls ----------
    async post(url, body) {
      const res = await fetch(url, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: body ? JSON.stringify(body) : undefined,
      });
      if (!res.ok) throw new Error(`${url} failed: ${res.status}`);
      return res.json();
    },

    reloadStage() {
      if (this._reloading) return;
      this._reloading = true;
      sessionStorage.clear();
      location.reload();
    },

    async reset() {
      if (!this.state.sample_data && !confirm("Saara khata data mit jayega (customers, entries, bills). Pakka?")) return;
      this.busy = true;
      try {
        await this.post("/api/demo/reset");
        this.reloadStage();
      } catch (e) {
        console.error(e);
        this.busy = false;
      }
    },

    async sendPayment() {
      this.busy = true;
      this.qrError = false;
      try {
        const r = await this.post("/api/payments/simulate", {
          payer_name: this.qr.payer.trim(),
          amount: Math.round(Number(this.qr.amount)),
        });
        this.qrResult =
          r.status === "MATCHED" ? `Matched to ${r.customer}. Khata updated.`
          : r.status === "NEEDS_REVIEW" ? "The AI is not sure. A question is waiting on the shopkeeper's phone."
          : "No customer matched. Counted as a normal sale.";
        this.drawer = false; // show the Soundbox and the phone
      } catch (e) {
        console.error(e);
        this.qrError = true;
        this.qrResult = "Payment failed. Check the name and amount.";
      } finally {
        this.busy = false;
      }
    },

    async prepareBatch() {
      this.busy = true;
      this.batchError = false;
      try {
        const r = await this.post("/api/reminders/prepare");
        this.batchResult = r.count
          ? `Batch ready: ${r.count} people, ${window.formatINR(r.total)}. Approve it on the shopkeeper's phone.`
          : "No one is due tonight.";
        if (r.count) {
          this.drawer = false;
          this.tab = "merchant";
        }
      } catch (e) {
        console.error(e);
        this.batchError = true;
        this.batchResult = "Could not prepare the batch.";
      } finally {
        this.busy = false;
      }
    },

    async toggleFakeTime() {
      try {
        this.state = await this.post("/api/demo/fake-time", { on: !this.state.fake_time });
      } catch (e) {
        console.error(e);
      }
    },

    async testSoundbox() {
      try {
        await this.post("/api/demo/soundbox-test");
      } catch (e) {
        console.error(e);
      }
    },
  }));
});
