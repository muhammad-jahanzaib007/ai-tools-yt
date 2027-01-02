import React from "react";
import { AbsoluteFill, Easing, interpolate, spring, useCurrentFrame, useVideoConfig } from "remotion";
import { SubscribeCard } from "./SubscribeCard";
import { loadFont } from "@remotion/google-fonts/Anton";

const { fontFamily } = loadFont("normal", { weights: ["400"], subsets: ["latin"] });

type Shape = { name: string; d: string; box: number[]; area: number };
export type TrueSizeProps = {
  a: Shape; b: Shape; ratio: number; step: number;
  seeds: number[][]; cells: number[][];
  hook: string[]; // one or two lines; the last is accented
  dropTo?: number; // frame the last copy sets off: the answer line starts just after
  last?: boolean;
};

export const TRUE_SIZE_FRAMES = 465;
const DROP_FROM = 24;
const PALETTE = ["#ff5d5d", "#ffb52e", "#ffe45e", "#4fe08a", "#36c5f0", "#6f7bff", "#d56bff"];

export const TrueSize: React.FC<TrueSizeProps> = ({ a, b, ratio, step, seeds, cells, hook, dropTo: DROP_TO = 285, last = true }) => {
  const f = useCurrentFrame();
  const { fps } = useVideoConfig();
  const n = seeds.length;
  const bw = b.box[2] - b.box[0];
  const bh = b.box[3] - b.box[1];
  const s = Math.min(980 / bw, 680 / bh);
  const ox = 540 - ((b.box[0] + b.box[2]) / 2) * s;
  const oy = 775 - ((b.box[1] + b.box[3]) / 2) * s;
  // Drops accelerate: slow enough to read the first few, then a rush.
  const at = (i: number) =>
    DROP_FROM + (DROP_TO - DROP_FROM) * Easing.in(Easing.poly(1.6))(n > 1 ? i / (n - 1) : 0);
  const landed = seeds.filter((_, i) => f >= at(i) + 14).length;
  const done = f >= at(n - 1) + 14;
  const count = done ? ratio.toFixed(1) : String(Math.min(landed, Math.floor(ratio)));
  const pop = spring({ frame: f - (at(n - 1) + 14), fps, config: { damping: 9 } });
  const start = { x: 540, y: 1440 };
  // The waiting copy is capped so a near-equal country cannot cover the captions;
  // each copy grows to true scale in flight, so what lands is always to scale.
  const rest = Math.min(s, 250 / (a.box[3] - a.box[1]));
  const ac = { x: (a.box[0] + a.box[2]) / 2, y: (a.box[1] + a.box[3]) / 2 };

  return (
    <AbsoluteFill style={{ background: "radial-gradient(circle at 50% 50%, #14324a, #061019 75%)", fontFamily }}>
      <div style={{ position: "absolute", top: 170, width: "100%", textAlign: "center", color: "#fff", fontSize: 92, lineHeight: 1.12, textTransform: "uppercase" }}>
        {hook.map((h, i) => (
          <div key={h} style={{ color: i === hook.length - 1 ? "#ffd23f" : "#fff" }}>{h}</div>
        ))}
      </div>
      <svg width={1080} height={1920} style={{ position: "absolute" }}>
        <g transform={`translate(${ox} ${oy}) scale(${s})`}>
          <path d={b.d} fill="#274b63" stroke="#cfe8f5" strokeWidth={3 / s} />
          {cells.map(([x, y, o], i) => {
            const t = interpolate(f, [at(o) + 12, at(o) + 22], [0, 1], { extrapolateLeft: "clamp", extrapolateRight: "clamp" });
            if (t === 0) return null;
            const k = step * 1.14 * t;
            return <rect key={i} x={x - k / 2} y={y - k / 2} width={k} height={k} fill={PALETTE[(o * 3) % PALETTE.length]} />;
          })}
          <path d={b.d} fill="none" stroke="#ffffff" strokeWidth={4 / s} />
        </g>
        {/* The real outline at the real scale, flying from its resting place. */}
        {seeds.map(([x, y], i) => {
          const t = interpolate(f, [at(i), at(i) + 14], [0, 1], { extrapolateLeft: "clamp", extrapolateRight: "clamp", easing: Easing.inOut(Easing.quad) });
          const fade = interpolate(f, [at(i) + 14, at(i) + 24], [1, 0], { extrapolateLeft: "clamp", extrapolateRight: "clamp" });
          if (t === 0 || fade === 0) return null;
          const px = start.x + (ox + x * s - start.x) * t;
          const py = start.y + (oy + y * s - start.y) * t - Math.sin(Math.PI * t) * 90;
          return (
            <path key={i} d={a.d} opacity={fade} fill={PALETTE[(i * 3) % PALETTE.length]} stroke="#fff" strokeWidth={4 / s}
              transform={`translate(${px} ${py}) scale(${rest + (s - rest) * t}) translate(${-ac.x} ${-ac.y})`} />
          );
        })}
        <path d={a.d} fill="#ff5d5d" stroke="#fff" strokeWidth={4 / rest}
          transform={`translate(${start.x} ${start.y}) scale(${rest * (1 + 0.05 * Math.sin(f / 6))}) translate(${-ac.x} ${-ac.y})`} />
      </svg>
      <div style={{ position: "absolute", top: 1330, left: 70, color: "#fff", fontSize: 150 + 40 * (done ? pop : 0), lineHeight: 1 }}>{count}</div>
      <div style={{ position: "absolute", top: 1530, left: 74, color: "#a9c6d6", fontSize: 38 }}>by land area</div>
      <div style={{ position: "absolute", top: 1400, right: 70, width: 290, textAlign: "right", color: "#fff", fontSize: 48, textTransform: "uppercase" }}>{a.name}</div>
      {last ? <SubscribeCard from={368} top={1150} fontFamily={fontFamily} /> : null}
    </AbsoluteFill>
  );
};
