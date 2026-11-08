/* Shared helpers for all pages. No framework, no build step.
 * Everything that renders server data uses DOM APIs / textContent (never
 * innerHTML with untrusted strings) to stay XSS-safe under a strict CSP. */
(function (global) {
  "use strict";

  // ------------------------------------------------------------------ config / http

  function config(id) {
    const el = document.getElementById(id || "page-config");
    return el ? JSON.parse(el.textContent) : {};
  }

  function csrfToken() {
    const m = document.cookie.match(/(?:^|; )csrftoken=([^;]*)/);
    if (m) return decodeURIComponent(m[1]);
    const input = document.querySelector("[name=csrfmiddlewaretoken]");
    return input ? input.value : "";
  }

  class ApiError extends Error {
    constructor(message, status, data) {
      super(message);
      this.status = status;
      this.data = data;
    }
  }

  function goToLogin() {
    window.location.href = "/login/?next=" + encodeURIComponent(window.location.pathname);
  }

  async function api(url, options) {
    options = options || {};
    const method = options.method || "GET";
    const init = { method, credentials: "same-origin", headers: { Accept: "application/json" } };
    if (options.body !== undefined) {
      init.headers["Content-Type"] = "application/json";
      init.body = JSON.stringify(options.body);
    }
    if (method !== "GET") init.headers["X-CSRFToken"] = csrfToken();
    const res = await fetch(url, init);
    if (res.status === 401) {
      goToLogin();
      throw new ApiError("Your session has expired.", 401, null);
    }
    const text = await res.text();
    let data = null;
    if (text) {
      try { data = JSON.parse(text); } catch (e) { data = null; }
    }
    if (!res.ok) {
      const msg = (data && (data.detail || (data.non_field_errors && data.non_field_errors[0]))) ||
        "Request failed (" + res.status + ")";
      throw new ApiError(msg, res.status, data);
    }
    return data;
  }

  // ------------------------------------------------------------------ DOM

  function h(tag, attrs) {
    const el = document.createElement(tag);
    if (attrs) {
      Object.keys(attrs).forEach(function (k) {
        const v = attrs[k];
        if (v === null || v === undefined || v === false) return;
        if (k === "class") el.className = v;
        else if (k === "text") el.textContent = v;
        else if (k.slice(0, 2) === "on" && typeof v === "function") el.addEventListener(k.slice(2), v);
        else el.setAttribute(k, v === true ? "" : v);
      });
    }
    for (let i = 2; i < arguments.length; i++) appendChild(el, arguments[i]);
    return el;
  }

  /** Replace an element's children, skipping null/false (replaceChildren would print "null"). */
  function fill(el) {
    const kids = [];
    for (let i = 1; i < arguments.length; i++) {
      const c = arguments[i];
      if (c === null || c === undefined || c === false) continue;
      kids.push(c instanceof Node ? c : document.createTextNode(String(c)));
    }
    el.replaceChildren.apply(el, kids);
  }

  function appendChild(el, child) {
    if (child === null || child === undefined || child === false) return;
    if (Array.isArray(child)) { child.forEach(function (c) { appendChild(el, c); }); return; }
    el.append(child instanceof Node ? child : document.createTextNode(String(child)));
  }

  /** Text-only element for Leaflet tooltips/popups (Leaflet renders plain strings as HTML). */
  function text(value) {
    const span = document.createElement("span");
    span.textContent = value === null || value === undefined ? "" : String(value);
    return span;
  }

  function toast(message, kind, ms) {
    let host = document.querySelector(".toast-host");
    if (!host) {
      host = h("div", { class: "toast-host", role: "status", "aria-live": "polite" });
      document.body.append(host);
    }
    const el = h("div", { class: "toast " + (kind || "") }, message);
    host.append(el);
    setTimeout(function () { el.remove(); }, ms || 5000);
  }

  // ------------------------------------------------------------------ time

  function safeLocale(fn) {
    try { return fn(); } catch (e) { return null; }
  }

  function fmtTime(iso, tz) {
    if (!iso) return "—";
    const d = new Date(iso);
    return safeLocale(function () {
      return d.toLocaleTimeString("en-IN", { hour: "numeric", minute: "2-digit", hour12: true, timeZone: tz || undefined });
    }) || d.toLocaleTimeString();
  }

  function fmtDateTime(iso, tz) {
    if (!iso) return "—";
    const d = new Date(iso);
    return safeLocale(function () {
      return d.toLocaleString("en-IN", {
        day: "2-digit", month: "short", hour: "numeric", minute: "2-digit", hour12: true, timeZone: tz || undefined,
      });
    }) || d.toLocaleString();
  }

  function timeAgo(iso) {
    if (!iso) return "never";
    const s = Math.max(0, (Date.now() - new Date(iso).getTime()) / 1000);
    if (s < 10) return "just now";
    if (s < 60) return Math.round(s) + " s ago";
    if (s < 3600) return Math.round(s / 60) + " min ago";
    if (s < 86400) return Math.round(s / 3600) + " h ago";
    return Math.round(s / 86400) + " d ago";
  }

  function secondsSince(iso) {
    return iso ? (Date.now() - new Date(iso).getTime()) / 1000 : Infinity;
  }

  function kmh(mps) {
    return mps === null || mps === undefined ? null : Math.round(mps * 3.6);
  }

  // ------------------------------------------------------------------ live socket

  /** Auto-reconnecting WebSocket with jittered exponential backoff + heartbeat. */
  class LiveSocket {
    constructor(path, handlers) {
      this.path = path;
      this.handlers = handlers || {};
      this.retry = 0;
      this.stopped = false;
      this.ws = null;
      this.timer = null;
      this.heartbeat = null;
      this.connect();
      const self = this;
      document.addEventListener("visibilitychange", function () {
        if (!document.hidden && self.ws && self.ws.readyState === WebSocket.CLOSED && !self.stopped) {
          clearTimeout(self.timer);
          self.retry = 0;
          self.connect();
        }
      });
    }

    url() {
      return (location.protocol === "https:" ? "wss://" : "ws://") + location.host + this.path;
    }

    setStatus(state) {
      this.state = state;
      if (this.handlers.onStatus) this.handlers.onStatus(state);
    }

    get isOpen() {
      return !!this.ws && this.ws.readyState === WebSocket.OPEN;
    }

    connect() {
      if (this.stopped) return;
      const self = this;
      this.setStatus("connecting");
      const ws = new WebSocket(this.url());
      this.ws = ws;
      ws.onopen = function () {
        self.retry = 0;
        self.setStatus("open");
        clearInterval(self.heartbeat);
        self.heartbeat = setInterval(function () {
          if (ws.readyState === WebSocket.OPEN) ws.send('{"type":"ping"}');
        }, 25000);
      };
      ws.onmessage = function (event) {
        let msg;
        try { msg = JSON.parse(event.data); } catch (e) { return; }
        if (msg.type === "pong") return;
        if (self.handlers.onMessage) self.handlers.onMessage(msg);
      };
      ws.onclose = function (event) {
        clearInterval(self.heartbeat);
        if (event.code === 4401) { goToLogin(); return; }
        if (event.code === 4403) { self.stopped = true; self.setStatus("forbidden"); return; }
        self.setStatus("closed");
        const delay = Math.min(30000, 1000 * Math.pow(2, self.retry)) * (0.7 + Math.random() * 0.6);
        self.retry += 1;
        self.timer = setTimeout(function () { self.connect(); }, delay);
      };
    }
  }

  function renderConn(el, state) {
    if (!el) return;
    const labels = { open: "Live", connecting: "Connecting…", closed: "Reconnecting…", forbidden: "No access" };
    el.className = "conn-status " + (state === "open" ? "ok" : "bad");
    el.replaceChildren(h("span", { class: "dot" + (state === "open" ? " live" : "") }), labels[state] || state);
  }

  // ------------------------------------------------------------------ maps

  const BUS_SVG =
    '<svg viewBox="0 0 24 24" fill="currentColor" aria-hidden="true"><path d="M4 16c0 .88.39 1.67 1 2.22V20a1 1 0 0 0 1 1h1a1 1 0 0 0 1-1v-1h8v1a1 1 0 0 0 1 1h1a1 1 0 0 0 1-1v-1.78c.61-.55 1-1.34 1-2.22V6c0-3.5-3.58-4-8-4s-8 .5-8 4v10zm3.5 1a1.5 1.5 0 1 1 0-3 1.5 1.5 0 0 1 0 3zm9 0a1.5 1.5 0 1 1 0-3 1.5 1.5 0 0 1 0 3zm1.5-6H6V6h12v5z"/></svg>';
  const SCHOOL_SVG =
    '<svg viewBox="0 0 24 24" fill="currentColor" aria-hidden="true"><path d="M5 13.18v4L12 21l7-3.82v-4L12 17l-7-3.82zM12 3 1 9l11 6 9-4.91V17h2V9L12 3z"/></svg>';

  function busIcon(state) {
    return L.divIcon({
      className: "bus-marker " + (state || ""),
      html: '<div class="pin">' + BUS_SVG + "</div>",
      iconSize: [38, 38],
      iconAnchor: [19, 19],
      popupAnchor: [0, -18],
    });
  }

  function campusIcon() {
    return L.divIcon({
      className: "bus-marker campus-marker",
      html: '<div class="pin">' + SCHOOL_SVG + "</div>",
      iconSize: [38, 38],
      iconAnchor: [19, 19],
    });
  }

  function makeMap(elementId, cfg) {
    const org = cfg.org || {};
    const center = org.campus ? [org.campus.lat, org.campus.lon] : cfg.defaultCenter;
    const zoom = org.campus ? org.map_zoom || 13 : 5;
    const map = L.map(elementId, { zoomControl: true }).setView(center, zoom);
    L.tileLayer(cfg.tileUrl, { maxZoom: cfg.maxZoom || 19, attribution: cfg.tileAttribution }).addTo(map);
    if (org.campus) {
      L.marker([org.campus.lat, org.campus.lon], { icon: campusIcon(), title: org.campus.name, zIndexOffset: -100 })
        .addTo(map)
        .bindTooltip(text(org.campus.name));
    }
    return map;
  }

  /** Glide a marker to a new position instead of jumping. */
  function animateMarker(marker, to, ms) {
    if (marker._btAnim) cancelAnimationFrame(marker._btAnim);
    const from = marker.getLatLng();
    const target = L.latLng(to[0], to[1]);
    if (document.hidden || from.distanceTo(target) > 3000) {
      marker.setLatLng(target);
      return;
    }
    const duration = ms || 1200;
    const start = performance.now();
    function step(now) {
      const t = Math.min(1, (now - start) / duration);
      const e = t < 0.5 ? 2 * t * t : -1 + (4 - 2 * t) * t;
      marker.setLatLng([from.lat + (target.lat - from.lat) * e, from.lng + (target.lng - from.lng) * e]);
      marker._btAnim = t < 1 ? requestAnimationFrame(step) : null;
    }
    marker._btAnim = requestAnimationFrame(step);
  }

  // ------------------------------------------------------------------ geo / ETA

  const RAD = Math.PI / 180;

  function haversine(a, b) {
    const dLat = (b[0] - a[0]) * RAD;
    const dLon = (b[1] - a[1]) * RAD;
    const s = Math.pow(Math.sin(dLat / 2), 2) +
      Math.cos(a[0] * RAD) * Math.cos(b[0] * RAD) * Math.pow(Math.sin(dLon / 2), 2);
    return 2 * 6371008.8 * Math.asin(Math.min(1, Math.sqrt(s)));
  }

  /** Pre-compute cumulative distances along a polyline [[lat, lon], ...]. */
  function buildPath(points) {
    const cum = [0];
    for (let i = 1; i < points.length; i++) cum.push(cum[i - 1] + haversine(points[i - 1], points[i]));
    return { points: points, cum: cum };
  }

  /** Distance along the path of the closest point to p, and how far p is from the path. */
  function projectOnPath(path, p) {
    let best = { along: 0, offset: Infinity };
    const pts = path.points;
    for (let i = 0; i < pts.length - 1; i++) {
      const a = pts[i], b = pts[i + 1];
      const kx = Math.cos(a[0] * RAD) * 111320, ky = 110540;
      const bx = (b[1] - a[1]) * kx, by = (b[0] - a[0]) * ky;
      const px = (p[1] - a[1]) * kx, py = (p[0] - a[0]) * ky;
      const len2 = bx * bx + by * by;
      const t = len2 > 0 ? Math.max(0, Math.min(1, (px * bx + py * by) / len2)) : 0;
      const dx = px - t * bx, dy = py - t * by;
      const offset = Math.sqrt(dx * dx + dy * dy);
      if (offset < best.offset) best = { along: path.cum[i] + t * (path.cum[i + 1] - path.cum[i]), offset: offset };
    }
    return best;
  }

  /** Rough arrival estimate of a bus to a stop. speedMps should be a smoothed speed. */
  function estimateArrival(path, bus, stop, speedMps) {
    let meters;
    let passed = false;
    if (path && path.points.length >= 2) {
      const pb = projectOnPath(path, bus);
      const ps = projectOnPath(path, stop);
      if (pb.offset > 1500) {
        meters = haversine(bus, stop) * 1.3; // bus is off its usual route
      } else {
        meters = ps.along - pb.along;
        if (meters < -150) passed = true;
        meters = Math.max(0, meters);
      }
    } else {
      meters = haversine(bus, stop) * 1.3; // straight line + typical road detour
    }
    const speed = Math.min(15, Math.max(4.5, speedMps || 0)); // clamp to 16–54 km/h
    return { meters: meters, minutes: meters / speed / 60, passed: passed };
  }

  // ------------------------------------------------------------------ PWA

  if ("serviceWorker" in navigator && (location.protocol === "https:" || location.hostname === "localhost")) {
    window.addEventListener("load", function () {
      navigator.serviceWorker.register("/sw.js").catch(function () {});
    });
  }

  global.BT = {
    config, api, ApiError, h, fill, text, toast,
    fmtTime, fmtDateTime, timeAgo, secondsSince, kmh,
    LiveSocket, renderConn,
    makeMap, busIcon, animateMarker,
    haversine, buildPath, projectOnPath, estimateArrival,
  };
})(window);
