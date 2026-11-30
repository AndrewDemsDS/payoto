import React from "react";
import { createRoot } from "react-dom/client";
import App from "./App.jsx";
// Nunito, bundled: the same look on every device, and no outside font request at the venue.
import "@fontsource/nunito/500.css";
import "@fontsource/nunito/600.css";
import "@fontsource/nunito/700.css";
import "@fontsource/nunito/800.css";
import "@fontsource/nunito/900.css";
import "./styles.css";

createRoot(document.getElementById("root")).render(<App />);
