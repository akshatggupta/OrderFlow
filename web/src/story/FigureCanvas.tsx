import { useEffect, useRef } from "react";

import { fitCanvas, token } from "../lib/canvas.ts";
import { onVisibleFrame } from "../lib/frame.ts";
import { mix } from "../lib/math.ts";
import { useStill } from "../lib/motion.ts";
import { useNear } from "../lib/near.ts";
import { FIGURES, STROKES, type FigureName, type Stroke } from "./figures.ts";

/** A moment at which every figure looks complete, for the still version. */
const STILL_AT = 8;

interface Props {
  name: FigureName;
  className: string | undefined;
}

/** Shows one figure. When the name changes, the strokes travel to their new places. */
export function FigureCanvas({ name, className }: Props) {
  const ref = useRef<HTMLCanvasElement>(null);
  const current = useRef(name);
  const still = useStill();
  const near = useNear(ref);

  useEffect(() => {
    current.current = name;
  }, [name]);

  useEffect(() => {
    const canvas = near ? ref.current : null;
    const ctx = canvas?.getContext("2d");
    if (!canvas || !ctx) return;
    const plain = token("--on-field");
    const bright = token("--sell-bright");
    const shown: Stroke[] = Array.from({ length: STROKES }, (_, i) =>
      FIGURES[current.current](i, STILL_AT),
    );
    let scale = 0;

    const draw = () => {
      ctx.setTransform(1, 0, 0, 1, 0, 0);
      ctx.clearRect(0, 0, canvas.width, canvas.height);
      ctx.setTransform(scale, 0, 0, scale, canvas.width / 2, canvas.height / 2);
      ctx.lineWidth = 0.013;
      for (const isBright of [false, true]) {
        ctx.strokeStyle = isBright ? bright : plain;
        ctx.beginPath();
        for (const stroke of shown) {
          if (stroke.bright !== isBright) continue;
          const dx = (Math.cos(stroke.angle) * stroke.length) / 2;
          const dy = (Math.sin(stroke.angle) * stroke.length) / 2;
          ctx.moveTo(stroke.x - dx, stroke.y - dy);
          ctx.lineTo(stroke.x + dx, stroke.y + dy);
        }
        ctx.stroke();
      }
    };

    const stopFitting = fitCanvas(canvas, () => {
      scale = Math.min(canvas.width, canvas.height) / 2.1;
      draw();
    });
    const stopFrames = still
      ? undefined
      : onVisibleFrame(canvas, (seconds, elapsed) => {
          const figure = FIGURES[current.current];
          shown.forEach((stroke, i) => {
            const goal = figure(i, seconds);
            // Each stroke has its own pace, so a figure assembles instead of sliding over.
            const follow = 1 - Math.exp(-elapsed * (5 + (i % 7) * 1.3));
            stroke.x = mix(stroke.x, goal.x, follow);
            stroke.y = mix(stroke.y, goal.y, follow);
            stroke.angle = mix(stroke.angle, goal.angle, follow);
            stroke.length = mix(stroke.length, goal.length, follow);
            stroke.bright = goal.bright;
          });
          draw();
        });
    return () => {
      stopFitting();
      stopFrames?.();
    };
  }, [still, near]);

  return <canvas ref={ref} className={className} aria-hidden="true" />;
}
