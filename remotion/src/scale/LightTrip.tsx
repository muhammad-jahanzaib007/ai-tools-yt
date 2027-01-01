import React from "react";
import { AbsoluteFill, interpolate, spring, useCurrentFrame, useVideoConfig } from "remotion";
import { loadFont } from "@remotion/google-fonts/Anton";

const { fontFamily } = loadFont("normal", { weights: ["400"], subsets: ["latin"] });
// seconds = real light travel time. The dot is never sped up.
export type Trip = { target: string; seconds: number; answer: string; color: string; radius: number; start: string; startColor: string; startRadius: number };
const BOTTOM = 1060;
const TOP = 520;

export const LightTrip: React.FC<{ trip: Trip; title: string[]; reveal: number }> = ({ trip, title, reveal }) => {
  const f = useCurrentFrame();
  const { fps } = useVideoConfig();
  const LAUNCH = 15;
  const t = Math.max(0, (f - LAUNCH) / fps);
  const y0 = BOTTOM - trip.startRadius;
  const y1 = TOP + trip.radius;
  const p = t / trip.seconds;
  const lap = Math.floor(p);
  const q = lap % 2 === 0 ? p - lap : 1 - (p - lap);
  const y = y0 + (y1 - y0) * q;
  const pop = spring({ frame: f - reveal, fps, config: { damping: 11 } });
  const pulse = 1 + 0.12 * Math.sin(f / 5);
  const pct = p * 100;
  return (
    <AbsoluteFill style={{ background: "radial-gradient(circle at 50% 45%, #0b1636, #03050c 70%)", fontFamily, color: "#fff" }}>
      <svg width={1080} height={1920} style={{ position: "absolute" }}>
        {Array.from({ length: 190 }, (_, i) => (
          <circle key={i} cx={(i * 7919) % 1080} cy={((i * 6131) % 1920 + f * (0.1 + (i % 3) * 0.12)) % 1920} r={0.8 + (i % 4) * 0.6} fill="#fff" opacity={0.25 + 0.35 * Math.abs(Math.sin(f / 25 + i))} />
        ))}
        <line x1={540} x2={540} y1={y0} y2={y1} stroke="#fff" opacity={0.25} strokeWidth={3} strokeDasharray="6 14" />
        <circle cx={540} cy={TOP} r={trip.radius * 1.5} fill={trip.color} opacity={0.14} />
        <circle cx={540} cy={TOP} r={trip.radius} fill={trip.color} />
        <circle cx={540} cy={BOTTOM} r={trip.startRadius * 1.5} fill={trip.startColor} opacity={0.14} />
        <circle cx={540} cy={BOTTOM} r={trip.startRadius} fill={trip.startColor} />
        <line x1={540} x2={540} y1={y0} y2={y} stroke="#ffd23f" strokeWidth={8} opacity={lap === 0 ? 0.8 : 0} />
        <circle cx={540} cy={y} r={40 * pulse} fill="#ffd23f" opacity={0.25} />
        <circle cx={540} cy={y} r={17} fill="#fff8c9" />
      </svg>
      <div style={{ position: "absolute", top: 170, width: "100%", textAlign: "center", fontSize: 92, lineHeight: 1.12, textTransform: "uppercase" }}>
        {title.map((h, i) => <div key={h} style={{ color: i === title.length - 1 ? "#ffd23f" : "#fff" }}>{h}</div>)}
      </div>
      <div style={{ position: "absolute", top: TOP - 30, left: 560 + trip.radius * 1.5, fontSize: 46, textTransform: "uppercase" }}>{trip.target}</div>
      <div style={{ position: "absolute", top: BOTTOM - 30, left: 560 + trip.startRadius * 1.5, fontSize: 46, textTransform: "uppercase" }}>{trip.start}</div>
      <div style={{ position: "absolute", top: 740, left: 70, fontSize: 92, fontVariantNumeric: "tabular-nums" }}>{t.toFixed(1)}s</div>
      <div style={{ position: "absolute", top: 850, left: 74, fontSize: 36, color: "#93a4c4" }}>
        {lap > 0 ? "arrived, and back again" : `${pct < 0.01 ? "under 0.01" : pct.toFixed(pct < 1 ? 2 : 0)}% of the way`}
      </div>
      <div style={{ position: "absolute", top: 1345, width: "100%", textAlign: "center", fontSize: 128, color: "#ffd23f", opacity: interpolate(f, [reveal, reveal + 6], [0, 1], { extrapolateLeft: "clamp", extrapolateRight: "clamp" }), transform: `scale(${0.6 + 0.4 * pop})` }}>{trip.answer}</div>
      <div style={{ position: "absolute", top: 1510, width: "100%", textAlign: "center", fontSize: 34, color: "#93a4c4" }}>light shown in real time, sizes not to scale</div>
    </AbsoluteFill>
  );
};
