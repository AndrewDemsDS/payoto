import React, { useEffect, useState } from "react";
import QRCode from "qrcode";
import { isReal } from "./mode.js";

// QR code for a URL, drawn locally (nothing is sent anywhere).
// alt: what a screen reader says. Never the link itself, which can carry the access key.
export function QR({ text, size = 180, alt = "QR code" }) {
  const [src, setSrc] = useState(null);
  useEffect(() => {
    let alive = true;
    QRCode.toDataURL(text, { margin: 1, width: size })
      .then((url) => alive && setSrc(url))
      .catch(() => alive && setSrc(null));
    return () => { alive = false; };
  }, [text, size]);
  return src ? <img className="qr" src={src} width={size} height={size} alt={alt} /> : null;
}

// Web NFC writes tags only in Chrome on Android, and only on HTTPS or localhost.
export const canWriteTags = typeof window !== "undefined" && "NDEFReader" in window;

// Write only. Never call makeReadOnly(): stickers are reused, and a locked tag cannot be fixed.
export async function writeTag(url) {
  const writer = new window.NDEFReader();
  await writer.write({ records: [{ recordType: "url", data: url }] });
}

export async function copyText(text) {
  try {
    await navigator.clipboard.writeText(text);
    return true;
  } catch {
    return false;
  }
}

// This computer: show the QR a phone scans once so it can log in and open tag links.
// user: the account open on this computer (demo only). The link carries it in the fragment, so the
// phone opens that account straight away instead of the demo start screen.
export function withAccount(url, user) {
  if (!url || !user || isReal) return url;
  return url + (url.includes("#") ? "&" : "#") + `as=${encodeURIComponent(user)}`;
}

export function ConnectPhone({ onClose, user }) {
  const [link, setLink] = useState(null);
  const [error, setError] = useState(null);
  useEffect(() => {
    fetch("/api/v1/auth/device-link")
      .then(async (r) => {
        const d = await r.json().catch(() => ({}));
        if (!r.ok) throw new Error(d?.error?.message || `${r.status}`);
        return d;
      })
      .then(setLink)
      .catch((e) => setError(e.message));
  }, []);
  return (
    <div className="sheet-back" onClick={onClose}>
      <div className="card sheet" onClick={(e) => e.stopPropagation()}>
        <div className="big">Connect a phone</div>
        {error && <div className="muted">{error}</div>}
        {link && !link.url && <div className="muted">{link.message}</div>}
        {link?.url && (
          <>
            <div className="muted small">Scan with the phone that will tap the tags. {isReal ? "The phone and this computer" : "Phone and laptop"} must be on the same network.</div>
            {link.key_required && <div className="warn-box">{isReal ? "Keep this code private" : "Do not show this on the projector"}: it lets a phone log in as anyone.</div>}
            <div className="connect-qr"><QR text={withAccount(link.url, user)} size={220} alt="QR code that connects a phone" /></div>
            {user && !isReal && <div className="muted small connect-as">The phone opens the same account as this computer.</div>}
            <div className="muted small">Server address for the phone: <span className="mono">{link.base}</span></div>
          </>
        )}
        <div className="row"><button className="out" onClick={onClose}>Close</button></div>
      </div>
    </div>
  );
}

// Phone: shown after scanning the connect QR.
export function Connected() {
  return (
    <div className="tap-page">
      <div className="wordmark" style={{ margin: "0 0 18px" }}>PAYOTO <small>works with Jinius</small></div>
      <div className="card">
        <div className="big">This phone is connected ✓</div>
        <div className="muted" style={{ marginTop: 8 }}>Tap the NFC tag on the crates to receive a delivery.</div>
        <a href={window.location.pathname}><button className="out" style={{ marginTop: 14 }}>Open the dashboard instead</button></a>
      </div>
    </div>
  );
}
