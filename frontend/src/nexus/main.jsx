import React from "react";
import { createRoot } from "react-dom/client";
import "@fontsource-variable/inter";
import "./nexus.css";
import NexusApp from "./NexusApp.jsx";
import SmallScreen from "./SmallScreen.jsx";

createRoot(document.getElementById("root")).render(<><NexusApp /><SmallScreen /></>);
