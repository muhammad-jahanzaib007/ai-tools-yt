import React from "react";
import { interpolate, spring, useCurrentFrame, useVideoConfig } from "remotion";

// Appears only after the answer has landed, so it never costs retention.
export const SubscribeCard: React.FC<{ from: number; top: number; fontFamily: string }> = ({ from, top, fontFamily }) => {
  const f = useCurrentFrame();
  const { fps } = useVideoConfig();
  if (f < from) return null;
  const inn = spring({ frame: f - from, fps, config: { damping: 12 } });
  const press = interpolate(f, [from + 28, from + 33, from + 38], [1, 0.9, 1], { extrapolateLeft: "clamp", extrapolateRight: "clamp" });
  const on = f >= from + 33;
  return (
    <div style={{ position: "absolute", top, width: "100%", display: "flex", justifyContent: "center", transform: `scale(${inn * press})`, fontFamily }}>
      <div style={{ background: on ? "#ffffff" : "#ff2d2d", color: on ? "#111" : "#fff", fontSize: 66, padding: "18px 56px", borderRadius: 60, textTransform: "uppercase", boxShadow: "0 14px 50px rgba(0,0,0,.55)" }}>
        {on ? "Subscribed" : "Subscribe for more"}
      </div>
    </div>
  );
};
