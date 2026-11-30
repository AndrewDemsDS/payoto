// The map canvas (it fills its framed box) with pan and zoom. Views give it a draw(ctx, view) function and a pick(x, y)
// for hover and click. World units: the view decides; `fit` is the world box to show at start.
import React, { forwardRef, useEffect, useImperativeHandle, useRef } from "react";

const reduced = () => window.matchMedia?.("(prefers-reduced-motion: reduce)").matches;

const Stage = forwardRef(function Stage({ draw, pick, onHover, onClick, fit, animate = false, deps = [], minZoom = 0.5, maxZoom = 40, hoverZoom = 0, label }, ref) {
  const canvas = useRef(null);
  const cam = useRef(null); // { x, y, k } world point at the centre, pixels per world unit
  const size = useRef({ w: 0, h: 0, dpr: 1 });
  const dirty = useRef(true);
  const target = useRef(null); // eased camera move
  const drawRef = useRef(draw);
  drawRef.current = draw;
  // the pointer handlers read these through a ref, so they are attached once, not on every render
  const on = useRef({});
  on.current = { pick, onHover, onClick };
  const t0 = useRef(performance.now());

  const fitCam = () => {
    const { w, h } = size.current;
    const [x0, y0, x1, y1] = fit;
    const k = Math.min(w / (x1 - x0), h / (y1 - y0));
    return { x: (x0 + x1) / 2, y: (y0 + y1) / 2, k, k0: k };
  };

  const view = () => {
    const { w, h } = size.current;
    const c = cam.current;
    return {
      w, h, k: c.k, zoom: c.k / c.k0, t: (performance.now() - t0.current) / 1000,
      dpr: size.current.dpr, cx: c.x, cy: c.y,
      // put the context in world units (for cached paths); lineWidth is then in world units too
      world: (ctx) => ctx.setTransform(size.current.dpr * c.k, 0, 0, size.current.dpr * c.k,
        size.current.dpr * (w / 2 - c.x * c.k), size.current.dpr * (h / 2 - c.y * c.k)),
      screen: (ctx) => ctx.setTransform(size.current.dpr, 0, 0, size.current.dpr, 0, 0),
      sx: (x) => (x - c.x) * c.k + w / 2,
      sy: (y) => (y - c.y) * c.k + h / 2,
      wx: (sx) => (sx - w / 2) / c.k + c.x,
      wy: (sy) => (sy - h / 2) / c.k + c.y,
    };
  };

  // move the camera: eased, or at once when the device asks for reduced motion
  const moveTo = (t) => {
    if (!cam.current) return;
    if (reduced()) { Object.assign(cam.current, t); target.current = null; }
    else target.current = t;
    dirty.current = true;
  };
  const api = {
    redraw: () => { dirty.current = true; },
    focus: (x, y, zoom, dx = 0) => {
      const k = cam.current.k0 * Math.max(minZoom, Math.min(maxZoom, zoom));
      moveTo({ x: x + dx / k, y, k }); // dx > 0 moves the point left, leaving room on the right
    },
    // slide the map by a number of screen pixels (dx > 0 moves what you see to the left)
    panBy: (dx, dy = 0) => {
      const c = target.current || cam.current;
      moveTo({ x: c.x + dx / c.k, y: c.y + dy / c.k, k: c.k });
    },
    reset: () => {
      const f = fitCam();
      moveTo({ x: f.x, y: f.y, k: f.k });
    },
    zoomBy: (f) => {
      const c = target.current || cam.current;
      moveTo({ x: c.x, y: c.y, k: Math.max(cam.current.k0 * minZoom, Math.min(cam.current.k0 * maxZoom, c.k * f)) });
    },
    view,
  };
  useImperativeHandle(ref, () => api);

  useEffect(() => { dirty.current = true; }, deps); // eslint-disable-line react-hooks/exhaustive-deps

  useEffect(() => {
    const el = canvas.current;
    const resize = () => {
      const r = el.getBoundingClientRect();
      if (!r.width || !r.height) return; // not laid out yet
      const dpr = Math.min(2, window.devicePixelRatio || 1);
      size.current = { w: r.width, h: r.height, dpr };
      el.width = Math.round(r.width * dpr);
      el.height = Math.round(r.height * dpr);
      const f = fitCam();
      if (!cam.current) cam.current = f;
      else { cam.current.k = cam.current.k / cam.current.k0 * f.k; cam.current.k0 = f.k; }
      dirty.current = true;
    };
    resize();
    const ro = new ResizeObserver(resize);
    ro.observe(el);

    let raf;
    const loop = () => {
      raf = requestAnimationFrame(loop);
      const tg = target.current;
      if (tg) {
        const c = cam.current;
        c.x += (tg.x - c.x) * 0.18;
        c.y += (tg.y - c.y) * 0.18;
        c.k += (tg.k - c.k) * 0.18;
        if (Math.abs(tg.k - c.k) / tg.k < 0.002 && Math.abs(tg.x - c.x) * c.k < 0.5 && Math.abs(tg.y - c.y) * c.k < 0.5) {
          Object.assign(c, tg);
          target.current = null;
        }
        dirty.current = true;
      }
      if (!dirty.current && !(animate && !reduced())) return;
      dirty.current = false;
      const ctx = el.getContext("2d");
      const { w, h, dpr } = size.current;
      ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
      ctx.clearRect(0, 0, w, h);
      drawRef.current(ctx, view());
    };
    loop();
    return () => { cancelAnimationFrame(raf); ro.disconnect(); };
  }, [animate]); // eslint-disable-line react-hooks/exhaustive-deps

  // pointer: drag to pan, wheel or pinch to zoom, hover and click to pick
  useEffect(() => {
    const el = canvas.current;
    const pts = new Map();
    let moved = false, last = null, pinch = null;
    const local = (e) => { const r = el.getBoundingClientRect(); return [e.clientX - r.left, e.clientY - r.top]; };
    const zoomAt = (sx, sy, f) => {
      const c = cam.current;
      const v = view();
      const wx = v.wx(sx), wy = v.wy(sy);
      const k = Math.max(c.k0 * minZoom, Math.min(c.k0 * maxZoom, c.k * f));
      c.k = k;
      c.x = wx - (sx - size.current.w / 2) / k;
      c.y = wy - (sy - size.current.h / 2) / k;
      target.current = null;
      dirty.current = true;
    };
    const down = (e) => {
      try { el.setPointerCapture(e.pointerId); } catch { /* a pointer that is already gone */ }
      pts.set(e.pointerId, local(e));
      moved = false;
      last = local(e);
      if (pts.size === 2) {
        const [a, b] = [...pts.values()];
        pinch = Math.hypot(a[0] - b[0], a[1] - b[1]);
      }
    };
    const move = (e) => {
      const p = local(e);
      if (pts.has(e.pointerId)) {
        pts.set(e.pointerId, p);
        if (pts.size === 2 && pinch) {
          const [a, b] = [...pts.values()];
          const d = Math.hypot(a[0] - b[0], a[1] - b[1]);
          zoomAt((a[0] + b[0]) / 2, (a[1] + b[1]) / 2, d / pinch);
          pinch = d;
          moved = true;
          return;
        }
        const dx = p[0] - last[0], dy = p[1] - last[1];
        if (Math.abs(dx) + Math.abs(dy) > 2 && !moved) { moved = true; on.current.onHover?.(null, null); }
        if (moved) {
          const c = cam.current;
          c.x -= dx / c.k;
          c.y -= dy / c.k;
          target.current = null;
          dirty.current = true;
          el.style.cursor = "grabbing";
        }
        last = p;
        return;
      }
      const { pick, onHover } = on.current;
      if (onHover && pick && e.pointerType !== "touch") { // a finger has no hover: tapping selects
        const v = view();
        const hit = pick(p[0], p[1], v);
        el.style.cursor = hit != null ? "pointer" : "grab";
        // zoomed out, dots and names sit close together and a hover card would flicker between them:
        // hovering only shows the card once you are zoomed in to hoverZoom or more (clicking always works)
        onHover(v.zoom >= hoverZoom ? hit : null, p);
      }
    };
    const up = (e) => {
      const p = local(e);
      const held = pts.delete(e.pointerId);
      if (pts.size < 2) pinch = null;
      if (pts.size) last = [...pts.values()][0]; // after a pinch, pan on from the finger still down
      el.style.cursor = "grab";
      const { pick, onClick } = on.current;
      if (held && !moved && pts.size === 0 && onClick && pick && e.button === 0) onClick(pick(p[0], p[1], view()), p);
    };
    const cancel = (e) => {
      pts.delete(e.pointerId);
      if (pts.size < 2) pinch = null;
      if (pts.size) last = [...pts.values()][0];
      el.style.cursor = "grab";
    };
    const leave = () => on.current.onHover?.(null, null);
    const wheel = (e) => {
      e.preventDefault();
      const [x, y] = local(e);
      zoomAt(x, y, Math.exp(-e.deltaY * (e.deltaMode === 1 ? 0.05 : 0.0016)));
      if (view().zoom < hoverZoom) on.current.onHover?.(null, null); // zoomed back out: the hover card goes
    };
    el.addEventListener("pointerdown", down);
    el.addEventListener("pointermove", move);
    el.addEventListener("pointerup", up);
    el.addEventListener("pointercancel", cancel);
    el.addEventListener("pointerleave", leave);
    el.addEventListener("wheel", wheel, { passive: false });
    el.style.cursor = "grab";
    return () => {
      el.removeEventListener("pointerdown", down);
      el.removeEventListener("pointermove", move);
      el.removeEventListener("pointerup", up);
      el.removeEventListener("pointercancel", cancel);
      el.removeEventListener("pointerleave", leave);
      el.removeEventListener("wheel", wheel);
    };
  }, [minZoom, maxZoom, hoverZoom]); // eslint-disable-line react-hooks/exhaustive-deps

  return <canvas ref={canvas} tabIndex={0} role="application" aria-roledescription="map"
    aria-label={(label || "Map of companies.") + " Drag to move. Scroll, pinch or press plus and minus to zoom. Arrow keys move it. To open one company, use Find a company in the top bar."}
    onKeyDown={(e) => {
      const step = { ArrowLeft: [-60, 0], ArrowRight: [60, 0], ArrowUp: [0, -60], ArrowDown: [0, 60] }[e.key];
      if (e.key === "+" || e.key === "=") { e.preventDefault(); api.zoomBy(1.4); }
      else if (e.key === "-") { e.preventDefault(); api.zoomBy(1 / 1.4); }
      else if (e.key === "0") { e.preventDefault(); api.reset(); }
      else if (step) { e.preventDefault(); api.panBy(step[0], step[1]); }
    }} />;
});

export default Stage;
