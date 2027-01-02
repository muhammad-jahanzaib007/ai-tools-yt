import React from "react";
import { AbsoluteFill } from "remotion";
import { loadFont as loadAnton } from "@remotion/google-fonts/Anton";
import { loadFont as loadMontserrat } from "@remotion/google-fonts/Montserrat";

// See The Scale: circles sharing one base point, each far bigger than the last.
// The mark is the channel's whole idea and still reads at 32px.
const { fontFamily: anton } = loadAnton("normal", { weights: ["400"], subsets: ["latin"] });
const { fontFamily: mont } = loadMontserrat("normal", { weights: ["700"], subsets: ["latin"] });
const BG = "radial-gradient(circle at 50% 50%, #14324a, #061019 75%)";
const RINGS: [number, string][] = [[50, "#36c5f0"], [34, "#ffd23f"], [19, "#ff5d5d"], [7, "#ffffff"]];

export const ScaleMark: React.FC<{ size: number }> = ({ size }) => (
  <svg width={size} height={size} viewBox="0 0 100 100">
    {RINGS.map(([r, c]) => <circle key={r} cx={50} cy={100 - r} r={r} fill={c} />)}
  </svg>
);

export const ScaleAvatar: React.FC = () => (
  <AbsoluteFill style={{ background: BG, alignItems: "center", justifyContent: "center" }}>
    <ScaleMark size={690} />
  </AbsoluteFill>
);

// 2560x1440; everything that matters stays in YouTube's central 1546x423 safe area.
export const ScaleCover: React.FC = () => (
  <AbsoluteFill style={{ background: BG, alignItems: "center", justifyContent: "center", overflow: "hidden" }}>
    <svg width={2560} height={1440} style={{ position: "absolute", opacity: 0.1 }}>
      {[260, 560, 1000, 1600].map((r) => <circle key={r} cx={1280} cy={1750 - r} r={r} fill="none" stroke="#cfe8f5" strokeWidth={5} />)}
    </svg>
    <div style={{ display: "flex", alignItems: "center", gap: 60 }}>
      <ScaleMark size={330} />
      <div>
        <div style={{ fontFamily: anton, fontSize: 168, lineHeight: 1.1, textTransform: "uppercase", whiteSpace: "nowrap", color: "#fff" }}>
          See The <span style={{ color: "#ffd23f" }}>Scale</span>
        </div>
        <div style={{ fontFamily: mont, fontWeight: 700, fontSize: 43, color: "#cfe8f5", marginTop: 14, whiteSpace: "nowrap" }}>
          How big, how far, how fast. Really.
        </div>
      </div>
    </div>
  </AbsoluteFill>
);
