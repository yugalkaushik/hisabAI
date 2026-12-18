// Push to talk (system design 7.0). Records only between the user's start and stop.
// webm/opus where supported (Chrome, Edge, Android), else mp4 (Safari). Auto-stops at 25 s,
// because Sarvam's speech to text takes at most 30 s per call.

(function () {
  const MAX_MS = 25000;
  const TYPES = ["audio/webm;codecs=opus", "audio/webm", "audio/mp4", "audio/ogg;codecs=opus"];

  class PushToTalk {
    static supported() {
      return !!(navigator.mediaDevices && navigator.mediaDevices.getUserMedia && window.MediaRecorder);
    }

    static pickType() {
      return TYPES.find((t) => MediaRecorder.isTypeSupported && MediaRecorder.isTypeSupported(t)) || "";
    }

    constructor({ onLevel = () => {}, onTick = () => {}, onAutoStop = () => {}, maxMs = MAX_MS } = {}) {
      Object.assign(this, { onLevel, onTick, onAutoStop, maxMs });
      this.chunks = [];
    }

    async start() {
      this.stream = await navigator.mediaDevices.getUserMedia({
        audio: { echoCancellation: true, noiseSuppression: true, channelCount: 1 },
      });
      const type = PushToTalk.pickType();
      this.recorder = new MediaRecorder(this.stream, type ? { mimeType: type } : undefined);
      this.mime = (this.recorder.mimeType || type || "audio/webm").split(";")[0];
      this.recorder.ondataavailable = (e) => e.data && e.data.size && this.chunks.push(e.data);
      this.recorder.start(250);
      this.startedAt = performance.now();

      // Level meter from the live input.
      try {
        const Ctx = window.AudioContext || window.webkitAudioContext;
        this.ctx = new Ctx();
        const source = this.ctx.createMediaStreamSource(this.stream);
        this.analyser = this.ctx.createAnalyser();
        this.analyser.fftSize = 512;
        source.connect(this.analyser);
        const buf = new Uint8Array(this.analyser.fftSize);
        const loop = () => {
          if (!this.analyser) return;
          this.analyser.getByteTimeDomainData(buf);
          let sum = 0;
          for (const v of buf) sum += ((v - 128) / 128) ** 2;
          this.onLevel(Math.min(1, Math.sqrt(sum / buf.length) * 4));
          this.raf = requestAnimationFrame(loop);
        };
        loop();
      } catch (_) {
        /* the meter is optional */
      }

      this.tick = setInterval(() => this.onTick(Math.floor((performance.now() - this.startedAt) / 1000)), 250);
      this.limit = setTimeout(() => this.onAutoStop(), this.maxMs);
    }

    stop() {
      return new Promise((resolve) => {
        if (!this.recorder || this.recorder.state === "inactive") {
          this.cleanup();
          return resolve(null);
        }
        this.recorder.onstop = () => {
          const blob = new Blob(this.chunks, { type: this.mime });
          this.cleanup();
          resolve(blob);
        };
        this.recorder.stop();
      });
    }

    cancel() {
      if (this.recorder && this.recorder.state !== "inactive") {
        this.recorder.onstop = null;
        this.recorder.stop();
      }
      this.cleanup();
    }

    cleanup() {
      clearInterval(this.tick);
      clearTimeout(this.limit);
      cancelAnimationFrame(this.raf);
      this.analyser = null;
      if (this.stream) this.stream.getTracks().forEach((t) => t.stop());
      if (this.ctx && this.ctx.state !== "closed") this.ctx.close().catch(() => {});
      this.stream = null;
      this.chunks = [];
    }
  }

  window.PushToTalk = PushToTalk;
})();
