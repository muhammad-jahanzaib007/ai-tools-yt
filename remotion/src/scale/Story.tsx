import React from "react";
import { AbsoluteFill, Sequence, useCurrentFrame } from "remotion";
import { loadFont } from "@remotion/google-fonts/Anton";
import { TrueSize } from "./TrueSize";
import { LightTrip, Trip } from "./LightTrip";
import { SubscribeCard } from "./SubscribeCard";
import france from "./data/uk-france.json";
import greenland from "./data/uk-greenland.json";
import australia from "./data/uk-australia.json";
import russia from "./data/uk-russia.json";

const { fontFamily } = loadFont("normal", { weights: ["400"], subsets: ["latin"] });
const MAPS: Record<string, typeof france> = { france, greenland, australia, russia };

// Every time here is measured from the recorded voice, so picture follows speech.
export type StoryProps = {
  kind: "map" | "light";
  frames: number;
  subscribeAt: number;
  chapters: { from: number; to: number; reveal: number; title: string[]; map?: string; trip?: Trip }[];
  captions: { from: number; to: number; text: string }[];
};

const Caption: React.FC<{ captions: StoryProps["captions"]; hideAfter: number }> = ({ captions, hideAfter }) => {
  const f = useCurrentFrame();
  const c = captions.find((x) => f >= x.from && f < x.to);
  if (!c || f >= hideAfter) return null;
  const words = c.text.split(" ");
  const size = 5;
  const pages = Math.ceil(words.length / size);
  const page = Math.min(pages - 1, Math.floor(((f - c.from) / (c.to - c.from)) * pages));
  return (
    <div style={{ position: "absolute", top: 1160, left: 60, right: 60, textAlign: "center", color: "#fff", fontFamily, fontSize: 62, lineHeight: 1.2, textShadow: "0 4px 18px #000, 0 0 4px #000" }}>
      {words.slice(page * size, page * size + size).join(" ")}
    </div>
  );
};

export const Story: React.FC<StoryProps> = ({ kind, subscribeAt, chapters, captions }) => (
  <AbsoluteFill style={{ background: "#061019" }}>
    {chapters.map((c, i) => (
      <Sequence key={i} from={c.from} durationInFrames={c.to - c.from}>
        {kind === "map" && c.map ? (
          <TrueSize {...MAPS[c.map]} hook={c.title} dropTo={c.reveal - c.from - 16} last={false} />
        ) : c.trip ? (
          <LightTrip trip={c.trip} title={c.title} reveal={c.reveal - c.from} />
        ) : null}
      </Sequence>
    ))}
    <Caption captions={captions} hideAfter={subscribeAt} />
    <SubscribeCard from={subscribeAt} top={1160} fontFamily={fontFamily} />
  </AbsoluteFill>
);

export const sampleStory: StoryProps = {
  kind: "map", frames: 300, subscribeAt: 260, captions: [{ from: 0, to: 200, text: "France looks about the same size as the UK" }],
  chapters: [{ from: 0, to: 300, reveal: 200, title: ["UK vs", "Russia"], map: "russia" }],
};
