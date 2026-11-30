// A short, friendly heads-up on small screens: Nexus draws a whole network, so it is made for a laptop
// or desktop. It still works on a phone; this only says so once. "Continue anyway" hides it, and the
// choice is kept on this device. Widening the window past the breakpoint hides it too.
import React, { useEffect, useRef, useState } from "react";
import { Monitor } from "lucide-react";

const KEY = "payoto.nexus.smallScreenOk";
const QUERY = "(max-width: 899px)";

const dismissedBefore = () => { try { return localStorage.getItem(KEY) === "1"; } catch { return false; } };

export default function SmallScreen() {
  const [small, setSmall] = useState(() => window.matchMedia?.(QUERY).matches ?? false);
  const [ok, setOk] = useState(dismissedBefore);
  const button = useRef(null);

  useEffect(() => {
    const mq = window.matchMedia?.(QUERY);
    if (!mq) return undefined;
    const on = () => setSmall(mq.matches);
    mq.addEventListener("change", on);
    return () => mq.removeEventListener("change", on);
  }, []);

  const open = small && !ok;
  useEffect(() => {
    if (!open) return undefined;
    button.current?.focus();
    const onKey = (e) => { if (e.key === "Escape") close(); };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [open]); // eslint-disable-line react-hooks/exhaustive-deps

  function close() {
    setOk(true);
    try { localStorage.setItem(KEY, "1"); } catch { /* private mode: it shows again next visit, that is fine */ }
  }

  if (!open) return null;
  return (
    <div className="nx-small" role="dialog" aria-modal="true" aria-labelledby="nx-small-t" aria-describedby="nx-small-d">
      <div className="nx-small-card">
        <span className="nx-small-ico" aria-hidden="true"><Monitor /></span>
        <h2 id="nx-small-t">Best on a bigger screen</h2>
        <p id="nx-small-d">Nexus draws the whole network, so it's made for a laptop or desktop. It works here, just a bit cramped.</p>
        <button ref={button} type="button" className="nx-small-go" onClick={close}>Continue anyway</button>
      </div>
    </div>
  );
}
