// Which version of the app this page is: the guided pitch demo, or the real app.
//
//   demo  /ui/?mode=demo  (also /demo)  story guide, "You are" row, presenter extras, demo buttons
//   real  /ui/?mode=real  (also /app)   sign in as one company; only what that company really does
//
// The URL decides; the choice is kept for this browser tab so links inside the app keep it.
// Default is "demo", so the pitch link keeps working. Both versions share the same backend data.

const KEY = "payoto.mode";

function fromUrl() {
  const m = new URLSearchParams(window.location.search).get("mode");
  return m === "demo" || m === "real" ? m : null;
}

function fromTab() {
  try {
    const m = sessionStorage.getItem(KEY);
    return m === "demo" || m === "real" ? m : null;
  } catch {
    return null;
  }
}

export const MODE = fromUrl() || fromTab() || "demo";
try { sessionStorage.setItem(KEY, MODE); } catch { /* private mode: the URL still decides */ }

export const isDemo = MODE === "demo";
export const isReal = MODE === "real";

// Stay on whichever build this page came from (/ui/, or a side-by-side one such as /teal/).
export const href = (mode) => `${window.location.pathname}?mode=${mode}`;

// Go to the other version (a full page load, so no state from one leaks into the other).
export function switchMode(mode) {
  try { sessionStorage.setItem(KEY, mode); } catch { /* fine */ }
  window.location.href = href(mode);
}
