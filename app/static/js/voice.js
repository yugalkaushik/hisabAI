// The mic sheet in the merchant app: push to talk, "Type instead", replies and action cards.
// Replies are spoken with Sarvam audio when the server sends a URL, else with the browser's voice.

document.addEventListener("alpine:init", () => {
  const BACKUP_PHRASES = [
    "Ramesh ko 300 aur likh do",
    "Ramesh ka kitna udhaar hai?",
    "Reminder bhej do",
    "Haan",
    "Aaj ke reminder taiyaar karo",
    "Haan, sab bhej do",
    "Kul kitna udhaar hai?",
  ];
  const HOLD_MS = 450;

  Alpine.data("voiceSheet", () => ({
    open: false,
    phase: "idle", // idle, listening, thinking
    seconds: 0,
    level: 0,
    turns: [],
    typing: false,
    typed: "",
    error: "",
    lang: "hi-IN",
    showBackup: false,
    backupPhrases: BACKUP_PHRASES,
    rec: null,
    pressedAt: 0,
    player: null,
    _titleTimer: null,

    // ---------- Opening and closing ----------
    show(startListening = true) {
      this.open = true;
      this.error = "";
      if (startListening && !this.typing) this.startRec();
    },

    close() {
      if (this.rec) this.rec.cancel();
      this.rec = null;
      this.stopSpeaking();
      this.phase = "idle";
      this.open = false;
      this.showBackup = false;
    },

    // Long press on the title shows backup phrases (for a mic failure on stage). Hidden by default.
    titleDown() {
      this._titleTimer = setTimeout(() => (this.showBackup = !this.showBackup), 700);
    },
    titleUp() {
      clearTimeout(this._titleTimer);
    },

    // ---------- Recording: tap to start, tap to stop, or press and hold ----------
    micDown() {
      this.pressedAt = Date.now();
      if (this.phase === "listening") this.stopRec();
      else if (this.phase === "idle") this.startRec();
    },

    micUp() {
      if (this.phase === "listening" && Date.now() - this.pressedAt > HOLD_MS) this.stopRec();
    },

    async startRec() {
      this.error = "";
      this.stopSpeaking();
      if (!window.PushToTalk || !PushToTalk.supported() || !window.isSecureContext) {
        this.typing = true;
        this.error = "Is browser mein mic nahi chal raha. Type karke likhiye.";
        return;
      }
      const rec = new PushToTalk({
        onLevel: (v) => (this.level = v),
        onTick: (s) => (this.seconds = s),
        onAutoStop: () => this.stopRec(),
      });
      this.seconds = 0;
      this.phase = "listening";
      try {
        await rec.start();
        this.rec = rec;
      } catch (err) {
        rec.cleanup();
        this.phase = "idle";
        this.typing = true;
        this.error =
          err && err.name === "NotAllowedError"
            ? "Mic ki permission nahi mili. Type karke likhiye."
            : "Mic shuru nahi ho paaya. Type karke likhiye.";
      }
    },

    async stopRec() {
      if (!this.rec) return;
      const rec = this.rec;
      this.rec = null;
      this.level = 0;
      this.phase = "thinking";
      const blob = await rec.stop();
      if (!blob || blob.size < 200) {
        this.phase = "idle";
        this.error = "Kuch sunai nahi diya. Phir se boliye.";
        return;
      }
      const ext = blob.type.includes("mp4") ? "m4a" : blob.type.includes("ogg") ? "ogg" : "webm";
      const form = new FormData();
      form.append("audio", blob, `turn.${ext}`);
      await this.send("/api/voice/turn", form);
    },

    // ---------- Typed words ----------
    async sendTyped(text) {
      text = (text || this.typed || "").trim();
      if (!text || this.phase === "thinking") return;
      this.typed = "";
      this.showBackup = false;
      const form = new FormData();
      form.append("text", text);
      await this.send("/api/voice/turn", form, text);
    },

    // ---------- Server ----------
    async send(url, body, typedText = null) {
      this.phase = "thinking";
      this.error = "";
      const pending = { you: typedText, reply: null, card: null, waiting: true };
      this.turns.push(pending);
      this.scrollDown();
      try {
        const isJson = !(body instanceof FormData);
        const res = await fetch(url, {
          method: "POST",
          headers: isJson ? { "Content-Type": "application/json" } : undefined,
          body: isJson ? JSON.stringify(body) : body,
        });
        const data = await res.json().catch(() => ({}));
        if (!res.ok) {
          this.turns.pop();
          this.error = data.message || "Kuch gadbad ho gayi. Phir se try kijiye.";
          if (data.error === "stt_unavailable") this.typing = true;
          return;
        }
        const turn = this.turns[this.turns.length - 1];
        turn.you = data.transcript || typedText;
        turn.reply = data.reply;
        turn.card = data.card ? { ...data.card, answered: null } : null;
        turn.waiting = false;
        this.lang = data.language || this.lang;
        this.speak(data.reply);
      } catch (e) {
        console.error(e);
        this.turns.pop();
        this.error = "Network mein dikkat. Phir se try kijiye.";
      } finally {
        this.phase = "idle";
        this.scrollDown();
      }
    },

    async answer(card, yes) {
      if (card.answered) return;
      card.answered = yes ? "yes" : "no";
      await this.send("/api/voice/confirm", { pending_action_id: card.id, answer: yes ? "yes" : "no", language: this.lang });
    },

    async pick(card, option) {
      if (card.answered) return;
      card.answered = option.customer_id;
      await this.send("/api/voice/pick", { customer_id: option.customer_id, language: this.lang });
    },

    // "Naya customer bana dun?": name (and amount) come from what was said, the rest is optional.
    async createCustomer(card) {
      if (card.saving || card.answered) return;
      card.saving = true;
      card.error = "";
      const body = {
        name: (card.name || "").trim(), name_native: card.name_native || "", phone: (card.phone || "").trim(),
        amount: String(card.amount || "").trim() || null, kind: card.kind || "UDHAAR",
        whatsapp_opt_in: !!card.whatsapp_opt_in, source: "VOICE", from_voice: true,
      };
      try {
        const res = await fetch("/api/customers", {
          method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body),
        });
        const data = await res.json().catch(() => ({}));
        if (!res.ok) {
          card.error = data.message || "Save nahi hua. Phir se try kijiye.";
          return;
        }
        card.customer_id = data.customer_id;
        card.result = data.message;
        card.answered = "created";
        if (window.toast) window.toast(data.message);
      } catch (e) {
        console.error(e);
        card.error = "Network mein dikkat. Phir se try kijiye.";
      } finally {
        card.saving = false;
      }
    },

    // ---------- Speaking the reply (merchant app only, rule R18) ----------
    stopSpeaking() {
      if (this.player) {
        this.player.pause();
        this.player = null;
      }
      if ("speechSynthesis" in window) speechSynthesis.cancel();
    },

    speak(reply) {
      if (!reply) return;
      this.stopSpeaking();
      const fallback = () => this.speakWithBrowser(reply.speak || reply.text, reply.lang);
      if (reply.audio_url) {
        this.player = new Audio(reply.audio_url);
        this.player.play().catch(fallback);
        this.player.onerror = fallback;
      } else {
        fallback();
      }
    },

    speakWithBrowser(text, lang) {
      if (!("speechSynthesis" in window) || !text) return;
      const utter = new SpeechSynthesisUtterance(text);
      utter.lang = lang || "hi-IN";
      const prefix = utter.lang.slice(0, 2);
      const voice = speechSynthesis.getVoices().find((v) => v.lang && v.lang.toLowerCase().startsWith(prefix));
      if (voice) utter.voice = voice;
      speechSynthesis.speak(utter);
    },

    replay(turn) {
      this.speak(turn.reply);
    },

    // ---------- Helpers for the template ----------
    get timer() {
      const s = Math.min(this.seconds, 25);
      return `0:${String(s).padStart(2, "0")}`;
    },

    bar(i) {
      const shape = [0.55, 0.8, 1, 0.8, 0.55][i];
      return `${Math.max(6, Math.round(this.level * shape * 34))}px`;
    },

    scrollDown() {
      this.$nextTick(() => {
        if (window.renderIcons) window.renderIcons(); // icons inside new cards
        const el = this.$refs.turns;
        if (el) el.scrollTop = el.scrollHeight;
      });
    },
  }));
});
