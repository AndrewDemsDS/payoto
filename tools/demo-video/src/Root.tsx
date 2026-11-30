import React from "react";
import { Composition } from "remotion";
import { Demo, FPS, TIMELINE } from "./Demo";

export const Root: React.FC = () => (
  <Composition id="Demo" component={Demo} durationInFrames={TIMELINE.total} fps={FPS} width={1920} height={1080} />
);
