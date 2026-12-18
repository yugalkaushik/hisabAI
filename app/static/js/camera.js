// "Click photo": camera sheet, preview, client-side resize and upload (system design 7.0).
//
// Phones (coarse pointer) open the native camera through <input capture>. Laptops get a live
// preview from getUserMedia with Capture, Switch camera and Gallery. Every photo is shown
// before it is sent, with Retake and Use photo. Nothing is uploaded without a tap.

(function () {
  const MAX_SIDE = 2000;
  const JPEG_QUALITY = 0.85;
  const TITLES = { khata: "Khata page", bill: "Supplier bill" };

  const isPhone = () => window.matchMedia("(pointer: coarse)").matches;
  const hasLiveCamera = () => !!(navigator.mediaDevices && navigator.mediaDevices.getUserMedia);

  function loadImage(blob) {
    return new Promise((resolve, reject) => {
      const url = URL.createObjectURL(blob);
      const img = new Image();
      img.onload = () => {
        URL.revokeObjectURL(url);
        resolve(img);
      };
      img.onerror = () => {
        URL.revokeObjectURL(url);
        reject(new Error("Ye photo khul nahi rahi."));
      };
      img.src = url;
    });
  }

  // Scale the longest side to 2000 px and export JPEG at 0.85. The server still fixes rotation.
  async function shrink(blob) {
    let source;
    try {
      source = await createImageBitmap(blob, { imageOrientation: "from-image" });
    } catch (_) {
      source = await loadImage(blob);
    }
    const w = source.width;
    const h = source.height;
    const scale = Math.min(1, MAX_SIDE / Math.max(w, h));
    const canvas = document.createElement("canvas");
    canvas.width = Math.round(w * scale);
    canvas.height = Math.round(h * scale);
    canvas.getContext("2d").drawImage(source, 0, 0, canvas.width, canvas.height);
    if (source.close) source.close();
    return new Promise((resolve, reject) =>
      canvas.toBlob((b) => (b ? resolve(b) : reject(new Error("Photo tayyar nahi hui."))), "image/jpeg", JPEG_QUALITY)
    );
  }

  document.addEventListener("alpine:init", () => {
    Alpine.data("cameraSheet", (start) => ({
      open: false,
      kind: "khata",
      mode: "live", // live, nocam, preview, sending
      stream: null,
      facing: "environment",
      photo: null,
      previewUrl: "",
      error: "",

      get title() {
        return TITLES[this.kind] || "Photo";
      },

      init() {
        window.addEventListener("pagehide", () => this.stopStream());
        if (start) this.$nextTick(() => this.choose(start, false));
      },

      choose(kind, fromTap = true) {
        this.kind = kind;
        this.photo = null;
        if (isPhone() && fromTap) {
          this.$refs.cameraInput.click(); // the phone's own camera app
          return;
        }
        this.open = true;
        this.startLive();
      },

      async startLive() {
        this.stopStream();
        if (!hasLiveCamera()) {
          this.mode = "nocam";
          this.error = "Is browser mein camera nahi khulta.";
          return;
        }
        this.mode = "live";
        try {
          this.stream = await navigator.mediaDevices.getUserMedia({
            video: { facingMode: this.facing, width: { ideal: 1920 }, height: { ideal: 1080 } },
            audio: false,
          });
          if (!this.open) return this.stopStream(); // closed while waiting for permission
          const video = this.$refs.video;
          video.srcObject = this.stream;
          await video.play().catch(() => {});
        } catch (e) {
          this.mode = "nocam";
          this.error = e && e.name === "NotAllowedError" ? "Camera ki permission nahi mili." : "Camera nahi khula.";
        }
      },

      stopStream() {
        if (this.stream) this.stream.getTracks().forEach((t) => t.stop());
        this.stream = null;
        if (this.$refs.video) this.$refs.video.srcObject = null;
      },

      switchCamera() {
        this.facing = this.facing === "environment" ? "user" : "environment";
        this.startLive();
      },

      capture() {
        const video = this.$refs.video;
        if (!video || !video.videoWidth) return;
        const canvas = document.createElement("canvas");
        canvas.width = video.videoWidth;
        canvas.height = video.videoHeight;
        canvas.getContext("2d").drawImage(video, 0, 0);
        canvas.toBlob((b) => b && this.setPhoto(b), "image/jpeg", 0.92);
        this.stopStream();
      },

      fromFile(event) {
        const file = event.target.files && event.target.files[0];
        event.target.value = ""; // the same file can be picked again
        if (!file) return;
        if (!/^image\/(jpeg|png|webp)$/.test(file.type)) {
          window.toast("Photo JPG, PNG ya WebP honi chahiye.");
          return;
        }
        this.stopStream();
        this.open = true;
        this.setPhoto(file);
      },

      setPhoto(blob) {
        if (this.previewUrl) URL.revokeObjectURL(this.previewUrl);
        this.photo = blob;
        this.previewUrl = URL.createObjectURL(blob);
        this.mode = "preview";
      },

      retake() {
        this.photo = null;
        if (isPhone()) {
          this.$refs.cameraInput.click();
        } else {
          this.startLive();
        }
      },

      close() {
        this.stopStream();
        this.open = false;
        this.mode = "live";
        this.photo = null;
      },

      async usePhoto() {
        if (!this.photo || this.mode === "sending") return;
        this.mode = "sending";
        try {
          const jpeg = await shrink(this.photo);
          const form = new FormData();
          form.append("image", jpeg, "photo.jpg");
          const res = await fetch(`/api/scan/${this.kind}`, { method: "POST", body: form });
          const data = await res.json().catch(() => ({}));
          if (!res.ok) throw new Error(data.detail || data.error || "Photo nahi bheji ja saki. Dobara koshish karein.");
          location.href = data.url;
        } catch (e) {
          this.mode = "preview";
          window.toast(e.message || "Photo nahi bheji ja saki.");
        }
      },
    }));
  });
})();
