import React, { useEffect, useRef, useState } from "react";
import jsQR from "jsqr";
import { ScanLine } from "lucide-react";

// Phone tab: scan a PAYOTO QR code (a sticker link or the "Connect a phone" code) with the camera and
// open it. Decoding runs on the phone; nothing is sent anywhere until the link itself is opened.

const isPayoto = (text) => {
  try {
    const u = new URL(text, window.location.href);
    return u.origin === window.location.origin && /^\/(ui|teal)\//.test(u.pathname);
  } catch {
    return false;
  }
};

export default function Scan() {
  const video = useRef(null);
  const canvas = useRef(null);
  const [state, setState] = useState("idle"); // idle | on | found | error
  const [found, setFound] = useState(null);
  const [err, setErr] = useState(null);

  useEffect(() => {
    if (state !== "on") return undefined;
    let stream = null, raf = 0, alive = true;
    navigator.mediaDevices.getUserMedia({ video: { facingMode: "environment" }, audio: false })
      .then((s) => {
        if (!alive) { s.getTracks().forEach((t) => t.stop()); return; }
        stream = s;
        video.current.srcObject = s;
        video.current.play().catch(() => {});
        const tick = () => {
          const v = video.current, c = canvas.current;
          if (!alive || !v || !c) return;
          if (v.readyState >= 2 && v.videoWidth) {
            const w = Math.min(640, v.videoWidth), h = Math.round((v.videoHeight * w) / v.videoWidth);
            c.width = w; c.height = h;
            const ctx = c.getContext("2d", { willReadFrequently: true });
            ctx.drawImage(v, 0, 0, w, h);
            const code = jsQR(ctx.getImageData(0, 0, w, h).data, w, h, { inversionAttempts: "dontInvert" });
            if (code?.data) {
              setFound(code.data);
              setState("found");
              return;
            }
          }
          raf = requestAnimationFrame(tick);
        };
        raf = requestAnimationFrame(tick);
      })
      .catch((e) => {
        setErr(e?.name === "NotAllowedError" ? "Camera access was refused. Allow the camera for this site and try again."
          : "This browser cannot open the camera here. It needs HTTPS (or localhost).");
        setState("error");
      });
    return () => { alive = false; cancelAnimationFrame(raf); stream?.getTracks().forEach((t) => t.stop()); };
  }, [state]);

  const ok = found && isPayoto(found);
  return (
    <>
      <div className="hero title-only"><div className="hero-label">Scan</div></div>
      <div className="ccard white wide scan-card">
        {state === "on" && (
          <div className="scan-view">
            <video ref={video} playsInline muted />
            <div className="scan-frame" aria-hidden="true"><i /></div>
            <canvas ref={canvas} hidden />
          </div>
        )}
        {state !== "on" && (
          <div className="scan-idle">
            <span className="scan-icon"><ScanLine size={34} aria-hidden /></span>
            {state === "found" ? (
              ok ? <><div className="cc-title">PAYOTO code found</div><div className="cc-sub">Opening it…</div></>
                : <><div className="cc-title">Not a PAYOTO code</div><div className="cc-sub mono scan-text">{found}</div></>
            ) : (
              <>
                <div className="cc-title">Scan a PAYOTO code</div>
                <div className="cc-sub">Point the camera at the QR on a delivery sticker, or at "Connect a phone" on the laptop.</div>
              </>
            )}
            {err && <div className="warn-box">{err}</div>}
          </div>
        )}
        <div className="cc-foot">
          {state === "on"
            ? <button className="out block" onClick={() => setState("idle")}>Stop</button>
            : <button className="brand block" onClick={() => { setFound(null); setErr(null); setState("on"); }}>{state === "idle" ? "Open the camera" : "Scan again"}</button>}
        </div>
      </div>
      <OpenFound url={ok ? found : null} />
    </>
  );
}

function OpenFound({ url }) {
  useEffect(() => { if (url) window.location.href = url; }, [url]);
  return null;
}
