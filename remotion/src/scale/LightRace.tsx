import React from "react";
import { AbsoluteFill, interpolate, useCurrentFrame } from "remotion";
import { SubscribeCard } from "./SubscribeCard";
import { loadFont } from "@remotion/google-fonts/Anton";

const { fontFamily } = loadFont("normal", { weights: ["400"], subsets: ["latin"] });

// Everything on screen is to one scale, and light moves in real time.
const KM_PER_LS = 299792.458;
const EARTH_D = 12742;
const MOON_D = 3474.8;
const DIST = 384400; // mean centre-to-centre distance
const TRIP_S = (DIST - EARTH_D / 2 - MOON_D / 2) / KM_PER_LS;
const FPS = 30;
export const LIGHT_RACE_FRAMES = 465;

const EARTH_Y = 1500;
const MOON_Y = 430;
const PX_KM = (EARTH_Y - MOON_Y) / DIST;
const LAUNCH = 60;
const HOP = Math.round(TRIP_S * FPS);

export const LightRace: React.FC = () => {
  const f = useCurrentFrame();
  const since = f - LAUNCH;
  const leg = Math.floor(since / HOP);
  const inLeg = (since - leg * HOP) / HOP;
  const er = (EARTH_D / 2) * PX_KM;
  const mr = (MOON_D / 2) * PX_KM;
  const y0 = EARTH_Y - er;
  const y1 = MOON_Y + mr;
  const up = leg % 2 === 0;
  const y = since < 0 ? y0 : up ? y0 + (y1 - y0) * inLeg : y1 + (y0 - y1) * inLeg;
  const secs = Math.max(0, since / FPS);
  const line =
    f < LAUNCH ? "This is light speed" :
    leg < 2 ? "In real time" :
    leg < 5 ? "Fastest thing there is" : "Mars? 3 minutes away";
  const hit = since > 0 ? interpolate(inLeg, [0, 0.35], [1, 0], { extrapolateRight: "clamp" }) : 0;
  return (
    <AbsoluteFill style={{ background: "#03050c", fontFamily, color: "#fff" }}>
      <svg width={1080} height={1920}>
        <defs>
          <radialGradient id="e" cx="35%" cy="35%"><stop offset="0" stopColor="#8fd3ff" /><stop offset=".6" stopColor="#1f6fd6" /><stop offset="1" stopColor="#0a2a66" /></radialGradient>
          <radialGradient id="m" cx="35%" cy="35%"><stop offset="0" stopColor="#fff" /><stop offset="1" stopColor="#8b8f99" /></radialGradient>
          <linearGradient id="t" x1="0" x2="0" y1={up ? 0 : 1} y2={up ? 1 : 0}><stop offset="0" stopColor="#fff6b0" /><stop offset="1" stopColor="#ffd23f" stopOpacity="0" /></linearGradient>
        </defs>
        {Array.from({ length: 170 }, (_, i) => (
          <circle key={i} cx={(i * 7919) % 1080} cy={(i * 6131) % 1920} r={0.8 + (i % 4) * 0.5} fill="#fff" opacity={0.25 + 0.3 * Math.abs(Math.sin(f / 25 + i))} />
        ))}
        <line x1={540} x2={540} y1={y0} y2={y1} stroke="#ffffff" opacity={0.16} strokeWidth={2} strokeDasharray="6 14" />
        {since >= 0 ? <rect x={534} width={12} height={150} y={up ? y : y - 150} fill="url(#t)" /> : null}
        {since >= 0 ? <circle cx={540} cy={y} r={17} fill="#fff8c9" style={{ filter: "drop-shadow(0 0 22px #ffd23f)" }} /> : null}
        {since >= 0 && leg > 0 ? <circle cx={540} cy={up ? EARTH_Y : MOON_Y} r={er + 90 * (1 - hit)} fill="none" stroke="#ffd23f" strokeWidth={5} opacity={hit} /> : null}
        <circle cx={540} cy={EARTH_Y} r={er} fill="url(#e)" />
        <circle cx={540} cy={MOON_Y} r={mr} fill="url(#m)" />
      </svg>
      <div style={{ position: "absolute", top: 180, width: "100%", textAlign: "center", fontSize: 84, textTransform: "uppercase", color: "#ffd23f" }}>{line}</div>
      <div style={{ position: "absolute", top: MOON_Y - 30, left: 600, fontSize: 44 }}>MOON</div>
      <div style={{ position: "absolute", top: EARTH_Y - 30, left: 600, fontSize: 44 }}>EARTH</div>
      <div style={{ position: "absolute", top: 930, left: 90, fontSize: 120, fontVariantNumeric: "tabular-nums" }}>{secs.toFixed(2)}s</div>
      <div style={{ position: "absolute", top: 1085, left: 94, fontSize: 40, color: "#93a4c4" }}>{Math.max(0, leg)} trips</div>
      <div style={{ position: "absolute", top: 960, right: 80, width: 300, textAlign: "right", fontSize: 38, color: "#93a4c4" }}>sizes and distance to scale</div>
      <SubscribeCard from={368} top={1180} fontFamily={fontFamily} />
    </AbsoluteFill>
  );
};
