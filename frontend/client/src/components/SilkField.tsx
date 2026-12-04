import { useEffect, useRef } from "react";

export default function SilkField({
  organized = false,
}: {
  organized?: boolean;
}) {
  const canvasRef = useRef<HTMLCanvasElement>(null);
  const target = useRef(organized ? 1 : 0);
  useEffect(() => {
    target.current = organized ? 1 : 0;
  }, [organized]);

  useEffect(() => {
    const canvas = canvasRef.current;
    if (!canvas) return;
    const context = canvas.getContext("2d", { alpha: true });
    if (!context) return;
    const reduced = window.matchMedia(
      "(prefers-reduced-motion: reduce)"
    ).matches;
    let width = 0,
      height = 0,
      frame = 0,
      last = 0,
      morph = target.current;
    let pointerX = 0,
      pointerY = 0,
      smoothX = 0,
      smoothY = 0;
    const resize = () => {
      const rect = canvas.getBoundingClientRect();
      width = rect.width;
      height = rect.height;
      const dpr = Math.min(window.devicePixelRatio || 1, 1.75);
      canvas.width = width * dpr;
      canvas.height = height * dpr;
      context.setTransform(dpr, 0, 0, dpr, 0, 0);
      last = 0;
    };
    const move = (event: PointerEvent) => {
      pointerX = event.clientX / window.innerWidth - 0.5;
      pointerY = event.clientY / window.innerHeight - 0.5;
    };
    const observer = new ResizeObserver(resize);
    observer.observe(canvas);
    window.addEventListener("pointermove", move, { passive: true });
    resize();
    const colors = ["132,174,213", "172,157,208", "219,183,164", "151,193,183"];
    const draw = (time: number) => {
      frame = requestAnimationFrame(draw);
      if (time - last < 32 || document.hidden) return;
      if (reduced && last > 0 && morph === target.current) return;
      last = time;
      smoothX = reduced ? 0 : smoothX + (pointerX - smoothX) * 0.035;
      smoothY = reduced ? 0 : smoothY + (pointerY - smoothY) * 0.035;
      morph = reduced
        ? target.current
        : morph + (target.current - morph) * 0.025;
      const t = reduced ? 0 : time * 0.00012;
      context.clearRect(0, 0, width, height);
      const count = width < 600 ? 150 : 252;
      for (let line = 0; line < count; line++) {
        const p = line / count;
        const group = Math.floor(p * 4);
        const f = (p * 4) % 1;
        context.beginPath();
        const alpha =
          (0.09 + Math.sin(f * Math.PI) * 0.23) * (1 - morph * 0.68);
        context.strokeStyle = `rgba(${colors[group]},${alpha})`;
        context.lineWidth = 0.65;
        for (let step = 0; step <= 110; step++) {
          const u = step / 110;
          const x = u * (width + 180) - 90;
          // Warped layers create long folded ribbons, not circular gradient blobs.
          const wave = Math.sin(u * 5.5 + group * 0.64 + t) * (height * 0.15);
          const twist =
            Math.cos(u * 8.2 - t * 0.65 + group * 1.2) * height * 0.075;
          const spread =
            (f - 0.5) * height * (0.19 + Math.sin(u * 3 + group) * 0.1);
          const base = height * (0.43 + group * 0.085);
          const y =
            base +
            wave +
            twist +
            spread +
            smoothY * 28 * Math.sin(u * Math.PI) +
            smoothX * 22 * Math.cos(u * 4);
          const networkY =
            height * 0.46 +
            Math.sin(u * 6.28 + group) * height * 0.11 +
            (f - 0.5) * 12;
          const resolvedY = y * (1 - morph) + networkY * morph;
          if (step === 0) context.moveTo(x, resolvedY);
          else context.lineTo(x, resolvedY);
        }
        context.stroke();
      }
      if (morph > 0.03) {
        const nodes = Array.from({ length: 8 }, (_, i) => ({
          x: width * (0.12 + (i % 4) * 0.25),
          y:
            height * (0.37 + Math.floor(i / 4) * 0.28 + Math.sin(i * 3) * 0.07),
        }));
        context.strokeStyle = `rgba(142,160,165,${morph * 0.25})`;
        context.lineWidth = 0.7;
        nodes.forEach((node, i) => {
          nodes.slice(i + 1).forEach((next, j) => {
            if ((i + j) % 3 === 0) {
              context.beginPath();
              context.moveTo(node.x, node.y);
              context.lineTo(next.x, next.y);
              context.stroke();
            }
          });
          context.beginPath();
          context.arc(node.x, node.y, 3, 0, Math.PI * 2);
          context.fillStyle = `rgba(133,162,153,${morph * 0.55})`;
          context.fill();
        });
      }
    };
    frame = requestAnimationFrame(draw);
    return () => {
      cancelAnimationFrame(frame);
      observer.disconnect();
      window.removeEventListener("pointermove", move);
    };
  }, []);

  return (
    <div className="silk-field" aria-hidden="true">
      <canvas ref={canvasRef} />
      <div className="silk-grain" />
    </div>
  );
}
