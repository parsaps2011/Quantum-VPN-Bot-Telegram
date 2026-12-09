/**
 * Quantum Core 3D Engine (zero external CDN dependencies — instant load in Iran).
 * Renders an interactive 3D glowing particle sphere + 3 tilted orbital quantum rings.
 * Responds to touch/mouse drag and changes color/pulse based on subscription health.
 */
(function () {
  const PALETTES = {
    active: { primary: [56, 189, 248], secondary: [16, 185, 129], ring: "rgba(56,189,248,0.45)" },
    warning: { primary: [245, 158, 11], secondary: [244, 63, 94], ring: "rgba(245,158,11,0.45)" },
    idle: { primary: [139, 92, 246], secondary: [56, 189, 248], ring: "rgba(139,92,246,0.45)" },
  };

  class QuantumCore3D {
    constructor(canvas) {
      this.canvas = canvas;
      this.ctx = canvas.getContext("2d");
      this.mode = "idle";
      this.rotX = 0.25;
      this.rotY = 0;
      this.velX = 0.002;
      this.velY = 0.007;
      this.dragging = false;
      this.lastX = 0;
      this.lastY = 0;
      this.t = 0;

      // Generate Fibonacci sphere points for uniform 3D distribution
      this.points = [];
      const N = 190;
      const golden = Math.PI * (3 - Math.sqrt(5));
      for (let i = 0; i < N; i++) {
        const y = 1 - (i / (N - 1)) * 2;
        const radius = Math.sqrt(1 - y * y);
        const theta = golden * i;
        this.points.push({
          x: Math.cos(theta) * radius,
          y,
          z: Math.sin(theta) * radius,
          phase: i * 0.13,
        });
      }

      this._bindEvents();
      this._resize();
      window.addEventListener("resize", () => this._resize());
      requestAnimationFrame(() => this._loop());
    }

    setMode(mode) {
      this.mode = PALETTES[mode] ? mode : "idle";
    }

    _resize() {
      const dpr = Math.min(window.devicePixelRatio || 1, 2);
      const rect = this.canvas.getBoundingClientRect();
      this.w = rect.width || 320;
      this.h = rect.height || 210;
      this.canvas.width = Math.round(this.w * dpr);
      this.canvas.height = Math.round(this.h * dpr);
      this.ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    }

    _bindEvents() {
      const start = (x, y) => {
        this.dragging = true;
        this.lastX = x;
        this.lastY = y;
      };
      const move = (x, y) => {
        if (!this.dragging) return;
        const dx = x - this.lastX;
        const dy = y - this.lastY;
        this.rotY += dx * 0.012;
        this.rotX += dy * 0.012;
        this.velY = dx * 0.0015;
        this.velX = dy * 0.0015;
        this.lastX = x;
        this.lastY = y;
      };
      const end = () => {
        this.dragging = false;
      };

      this.canvas.addEventListener("mousedown", (e) => start(e.clientX, e.clientY));
      window.addEventListener("mousemove", (e) => move(e.clientX, e.clientY));
      window.addEventListener("mouseup", end);

      this.canvas.addEventListener("touchstart", (e) => {
        if (e.touches[0]) start(e.touches[0].clientX, e.touches[0].clientY);
      }, { passive: true });
      this.canvas.addEventListener("touchmove", (e) => {
        if (e.touches[0]) move(e.touches[0].clientX, e.touches[0].clientY);
      }, { passive: true });
      this.canvas.addEventListener("touchend", end);
    }

    _project(x, y, z, radius) {
      const cosY = Math.cos(this.rotY), sinY = Math.sin(this.rotY);
      const cosX = Math.cos(this.rotX), sinX = Math.sin(this.rotX);

      const x1 = x * cosY - z * sinY;
      const z1 = z * cosY + x * sinY;
      const y2 = y * cosX - z1 * sinX;
      const z2 = z1 * cosX + y * sinX;

      const fov = 3.2;
      const scale = fov / (fov - z2);
      return {
        sx: this.w / 2 + x1 * radius * scale,
        sy: this.h / 2 + y2 * radius * scale,
        z: z2,
        scale,
      };
    }

    _drawRing(radius, tiltX, tiltZ, color) {
      const ctx = this.ctx;
      ctx.beginPath();
      const steps = 64;
      for (let i = 0; i <= steps; i++) {
        const a = (i / steps) * Math.PI * 2;
        let x = Math.cos(a);
        let y = Math.sin(a) * Math.cos(tiltX);
        let z = Math.sin(a) * Math.sin(tiltX);
        const cz = Math.cos(tiltZ), sz = Math.sin(tiltZ);
        const rx = x * cz - y * sz;
        const ry = x * sz + y * cz;
        const p = this._project(rx, ry, z, radius);
        if (i === 0) ctx.moveTo(p.sx, p.sy);
        else ctx.lineTo(p.sx, p.sy);
      }
      ctx.strokeStyle = color;
      ctx.lineWidth = 1.25;
      ctx.stroke();
    }

    _loop() {
      this.t += 0.025;
      if (!this.dragging) {
        this.rotY += this.velY;
        this.rotX += this.velX;
        this.velY += (0.007 - this.velY) * 0.03;
        this.velX += (0.0018 - this.velX) * 0.03;
      }

      const ctx = this.ctx;
      ctx.clearRect(0, 0, this.w, this.h);

      const pal = PALETTES[this.mode];
      const pulse = 1 + Math.sin(this.t * 1.8) * 0.045;
      const baseR = Math.min(this.w, this.h) * 0.34 * pulse;

      // Inner cosmic glow
      const grad = ctx.createRadialGradient(
        this.w / 2, this.h / 2, 6,
        this.w / 2, this.h / 2, baseR * 1.45
      );
      grad.addColorStop(0, `rgba(${pal.primary.join(",")}, 0.42)`);
      grad.addColorStop(0.55, `rgba(${pal.secondary.join(",")}, 0.14)`);
      grad.addColorStop(1, "rgba(0,0,0,0)");
      ctx.fillStyle = grad;
      ctx.beginPath();
      ctx.arc(this.w / 2, this.h / 2, baseR * 1.45, 0, Math.PI * 2);
      ctx.fill();

      // 3 Quantum orbital rings
      this._drawRing(baseR * 1.22, 1.15, this.t * 0.3, pal.ring);
      this._drawRing(baseR * 1.32, 0.72, -this.t * 0.22 + 1.1, "rgba(139,92,246,0.32)");
      this._drawRing(baseR * 1.12, 1.48, this.t * 0.18 + 2.2, "rgba(16,185,129,0.28)");

      // Projected particles sorted back-to-front
      const projected = this.points.map((pt) => {
        const wobble = 1 + Math.sin(this.t * 2 + pt.phase) * 0.03;
        return {
          ...this._project(pt.x * wobble, pt.y * wobble, pt.z * wobble, baseR),
          phase: pt.phase,
        };
      });
      projected.sort((a, b) => a.z - b.z);

      for (const p of projected) {
        const alpha = Math.max(0.18, Math.min(1, (p.z + 1.2) / 2.2));
        const mix = (Math.sin(p.phase + this.t) + 1) / 2;
        const r = Math.round(pal.primary[0] * (1 - mix) + pal.secondary[0] * mix);
        const g = Math.round(pal.primary[1] * (1 - mix) + pal.secondary[1] * mix);
        const b = Math.round(pal.primary[2] * (1 - mix) + pal.secondary[2] * mix);
        ctx.fillStyle = `rgba(${r},${g},${b},${alpha.toFixed(2)})`;
        ctx.beginPath();
        ctx.arc(p.sx, p.sy, Math.max(1.1, p.scale * 2.1), 0, Math.PI * 2);
        ctx.fill();
      }

      requestAnimationFrame(() => this._loop());
    }
  }

  window.QuantumCore3D = QuantumCore3D;
})();
