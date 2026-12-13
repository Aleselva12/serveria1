import { useEffect, useRef } from "react";
import { subscribeTheme } from "../../services/themePreferences";

// Ported from FRONTENDCORA's V2NeuralMap: a Fibonacci sphere drawn with Canvas 2D.
const goldenAngle = 2.399963;
const nodes = Array.from({ length: 180 }, (_, index) => {
  const y = 1 - (index / 179) * 2;
  const ring = Math.sqrt(1 - y * y);
  return { x: Math.cos(index * goldenAngle) * ring, y, z: Math.sin(index * goldenAngle) * ring };
});
const dust = Array.from({ length: 380 }, (_, index) => ({
  angle: index * goldenAngle, radius: Math.sqrt(index / 380) * .13,
  opacity: .45 + Math.sin(index * 7) * .3, tilt: Math.cos(index * .8),
}));

export default function HomeSphere({ paused, scaffoldOnly = false }: { paused: boolean; scaffoldOnly?: boolean }) {
  const ref = useRef<HTMLCanvasElement>(null);
  const angle = useRef(0);

  useEffect(() => {
    const canvas = ref.current;
    const ctx = canvas?.getContext("2d");
    if (!canvas || !ctx) return;

    const motion = window.matchMedia("(prefers-reduced-motion: reduce)");
    let frame = 0;
    let size = 0;
    let previousTime = 0;
    let line = "";
    let colors: string[] = [];

    function draw() {
      if (!ctx || size <= 0) return;
      ctx.clearRect(0, 0, size, size);
      const center = size / 2;
      const radius = size * .4;
      const sin = Math.sin(angle.current), cos = Math.cos(angle.current);
      const points = nodes.map(p => ({
        x: (p.x * cos - p.z * sin) * radius + center,
        y: p.y * radius + center,
        z: p.x * sin + p.z * cos,
      }));
      const reach = (size * .105) ** 2;
      ctx.strokeStyle = line;
      ctx.lineWidth = .7;

      for (const [index, p] of points.entries()) {
        ctx.globalAlpha = .25 + (p.z + 1) * .22;
        ctx.beginPath();
        for (let other = index + 1; other < points.length; other++) {
          const q = points[other];
          if ((p.x - q.x) ** 2 + (p.y - q.y) ** 2 < reach && Math.abs(p.z - q.z) < .45) {
            ctx.moveTo(p.x, p.y);
            ctx.lineTo(q.x, q.y);
          }
        }
        ctx.stroke();
        if (scaffoldOnly) continue;
        ctx.globalAlpha = .25 + (p.z + 1) * .35;
        ctx.fillStyle = colors[index % 3];
        ctx.beginPath();
        ctx.arc(p.x, p.y, p.z > 0 ? 1.6 : .8, 0, Math.PI * 2);
        ctx.fill();
      }

      for (const [index, p] of (scaffoldOnly ? [] : dust).entries()) {
        const a = p.angle + angle.current * 2;
        ctx.globalAlpha = p.opacity;
        ctx.fillStyle = colors[index % 3];
        ctx.fillRect(center + Math.cos(a) * p.radius * size, center + Math.sin(a) * p.radius * size * p.tilt, 1.5, 1.5);
      }
      ctx.globalAlpha = 1;
    }

    function tick(time: number) {
      if (previousTime) angle.current += Math.min(time - previousTime, 34) * .000102;
      previousTime = time;
      draw();
      frame = requestAnimationFrame(tick);
    }

    function syncMotion() {
      cancelAnimationFrame(frame);
      previousTime = 0;
      if (paused || motion.matches || document.hidden) draw();
      else frame = requestAnimationFrame(tick);
    }

    function updateColors() {
      if (!canvas) return;
      const styles = getComputedStyle(canvas);
      // Use resolved colors from the selected preset, including the orbit line.
      colors = ["--v2-text", "--v2-accent", "--v2-link"].map(key => styles.getPropertyValue(key).trim());
      line = canvas.parentElement ? getComputedStyle(canvas.parentElement).borderTopColor : styles.color;
      draw();
    }
    updateColors();

    const resize = new ResizeObserver(([entry]) => {
      size = entry.contentRect.width;
      const ratio = Math.min(window.devicePixelRatio, 2);
      canvas.width = Math.round(size * ratio);
      canvas.height = Math.round(size * ratio);
      ctx.setTransform(ratio, 0, 0, ratio, 0, 0);
      draw();
    });
    resize.observe(canvas);
    const unsubscribe = subscribeTheme(updateColors);
    motion.addEventListener("change", syncMotion);
    document.addEventListener("visibilitychange", syncMotion);
    syncMotion();
    return () => {
      cancelAnimationFrame(frame);
      resize.disconnect();
      unsubscribe();
      motion.removeEventListener("change", syncMotion);
      document.removeEventListener("visibilitychange", syncMotion);
    };
  }, [paused, scaffoldOnly]);

  return <canvas ref={ref} className="home-sphere-canvas" aria-hidden="true" />;
}
