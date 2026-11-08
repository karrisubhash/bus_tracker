/* College admin: live map of every running bus. */
(function () {
  "use strict";
  const cfg = BT.config();
  const h = BT.h;
  const tz = cfg.org && cfg.org.timezone;
  const map = BT.makeMap("map", cfg);

  const buses = new Map(); // trip_id -> { data, marker, state }
  const routeLayers = new Map(); // route_id -> L.LayerGroup | "loading"
  const listEl = document.getElementById("bus-list");
  const countEl = document.getElementById("bus-count");
  const issueCountEl = document.getElementById("issue-count");
  const connEl = document.getElementById("conn-status");
  let selectedId = null;
  let fittedOnce = false;

  function isStale(d) {
    return BT.secondsSince(d.updated_at) > cfg.staleSeconds;
  }

  function markerState(d) {
    if (d.has_issue) return "issue";
    if (d.lat === null || isStale(d)) return "stale";
    return "";
  }

  // ---------------------------------------------------------------- routes

  async function ensureRoute(routeId) {
    if (!routeId || routeLayers.has(routeId)) return;
    routeLayers.set(routeId, "loading");
    try {
      const route = await BT.api(cfg.routeUrlTemplate.replace("{id}", routeId));
      const group = L.layerGroup();
      if (route.path.length >= 2) {
        L.polyline(route.path, { color: "#2563eb", weight: 4, opacity: 0.5 }).addTo(group);
      }
      route.stops.forEach(function (s) {
        L.circleMarker([s.lat, s.lon], { radius: 5, color: "#1d4ed8", weight: 2, fillColor: "#fff", fillOpacity: 1 })
          .bindTooltip(BT.text(s.name + (s.scheduled_time ? " · " + s.scheduled_time : "")))
          .addTo(group);
      });
      group.addTo(map);
      routeLayers.set(routeId, group);
    } catch (e) {
      routeLayers.delete(routeId);
    }
  }

  function dropRouteIfUnused(routeId) {
    for (const entry of buses.values()) if (entry.data.route_id === routeId) return;
    const layer = routeLayers.get(routeId);
    if (layer && layer !== "loading") map.removeLayer(layer);
    routeLayers.delete(routeId);
  }

  // ---------------------------------------------------------------- markers

  function popupContent(d) {
    const speed = BT.kmh(d.speed);
    return h(
      "div",
      null,
      h("strong", null, d.bus),
      d.bus_name ? h("div", { class: "muted small" }, d.bus_name) : null,
      h("div", null, "Route: " + (d.route || "—")),
      h("div", null, "Driver: " + (d.driver || "—")),
      h("div", null, "Speed: " + (speed === null ? "—" : speed + " km/h")),
      h("div", { class: "muted small" }, "Updated " + BT.timeAgo(d.updated_at)),
      d.has_issue ? h("div", { class: "badge badge-issue" }, "⚠ " + (d.issue_text || "Issue")) : null
    );
  }

  function upsert(d) {
    let entry = buses.get(d.trip_id);
    if (!entry) {
      entry = { data: {}, marker: null, state: null };
      buses.set(d.trip_id, entry);
    }
    Object.assign(entry.data, d);
    const data = entry.data;
    ensureRoute(data.route_id);

    if (data.lat !== null && data.lat !== undefined) {
      if (!entry.marker) {
        entry.marker = L.marker([data.lat, data.lon], { icon: BT.busIcon(markerState(data)), title: data.bus, riseOnHover: true })
          .addTo(map)
          .bindTooltip(BT.text(data.bus), { permanent: true, direction: "top", offset: [0, -20], className: "bus-label" })
          .bindPopup(function () { return popupContent(entry.data); });
        entry.marker.on("click", function () { select(data.trip_id, false); });
        entry.state = markerState(data);
      } else {
        BT.animateMarker(entry.marker, [data.lat, data.lon]);
      }
      refreshIcon(entry);
    }
  }

  function refreshIcon(entry) {
    const state = markerState(entry.data);
    if (entry.marker && state !== entry.state) {
      entry.marker.setIcon(BT.busIcon(state));
      entry.state = state;
    }
  }

  function remove(tripId) {
    const entry = buses.get(tripId);
    if (!entry) return;
    if (entry.marker) map.removeLayer(entry.marker);
    buses.delete(tripId);
    dropRouteIfUnused(entry.data.route_id);
    if (selectedId === tripId) selectedId = null;
  }

  // ---------------------------------------------------------------- side list

  function statusBadge(d) {
    if (d.has_issue) return h("span", { class: "badge badge-issue" }, "Issue");
    if (d.lat === null) return h("span", { class: "badge badge-stale" }, "Waiting for GPS");
    if (isStale(d)) return h("span", { class: "badge badge-stale" }, "Signal lost");
    return h("span", { class: "badge badge-ongoing" }, h("span", { class: "dot live" }), "Live");
  }

  function renderList() {
    const items = Array.from(buses.values(), function (e) { return e.data; }).sort(function (a, b) {
      return (b.has_issue - a.has_issue) || String(a.bus).localeCompare(String(b.bus));
    });
    countEl.textContent = items.length;
    const issues = items.filter(function (d) { return d.has_issue; }).length;
    issueCountEl.textContent = issues ? issues + " issue" + (issues > 1 ? "s" : "") : "";
    issueCountEl.classList.toggle("hidden", !issues);

    if (!items.length) {
      listEl.replaceChildren(
        h("div", { class: "empty" }, h("div", { class: "big" }, "🚌"), h("p", null, "No buses are running right now."),
          h("p", { class: "small" }, "Buses appear here as soon as a driver starts a trip."))
      );
      return;
    }
    listEl.replaceChildren.apply(listEl, items.map(function (d) {
      const speed = BT.kmh(d.speed);
      return h(
        "button",
        {
          type: "button",
          class: "bus-item" + (d.has_issue ? " issue" : "") + (selectedId === d.trip_id ? " selected" : ""),
          onclick: function () { select(d.trip_id, true); },
        },
        h("div", { class: "row" }, h("span", { class: "title" }, d.bus), statusBadge(d)),
        h("div", { class: "small" }, (d.route || "—") + " · " + (d.driver || "No driver")),
        h("div", { class: "small muted" },
          "Updated " + BT.timeAgo(d.updated_at) + (speed !== null ? " · " + speed + " km/h" : "") +
          (d.started_at ? " · started " + BT.fmtTime(d.started_at, tz) : "")),
        d.has_issue ? h("div", { class: "small", style: "margin-top:4px;font-weight:600" }, "⚠ " + (d.issue_text || "Issue reported")) : null
      );
    }));
  }

  function select(tripId, pan) {
    selectedId = tripId;
    const entry = buses.get(tripId);
    if (entry && entry.marker && pan) {
      map.setView(entry.marker.getLatLng(), Math.max(map.getZoom(), 15));
      entry.marker.openPopup();
    }
    renderList();
  }

  function fitAll() {
    const points = [];
    buses.forEach(function (e) { if (e.marker) points.push(e.marker.getLatLng()); });
    if (points.length === 1) map.setView(points[0], 15);
    else if (points.length > 1) map.fitBounds(L.latLngBounds(points).pad(0.2), { maxZoom: 15 });
  }

  // ---------------------------------------------------------------- events

  function handle(msg) {
    switch (msg.type) {
      case "snapshot": {
        const live = new Set(msg.buses.map(function (b) { return b.trip_id; }));
        Array.from(buses.keys()).forEach(function (id) { if (!live.has(id)) remove(id); });
        msg.buses.forEach(upsert);
        if (!fittedOnce && msg.buses.length) { fitAll(); fittedOnce = true; }
        break;
      }
      case "trip_started":
        upsert(msg);
        BT.toast("🚌 " + msg.bus + " started " + (msg.route || "a trip"), "success");
        break;
      case "bus_location":
      case "issue_resolved":
        upsert(msg);
        break;
      case "issue_reported":
        upsert(msg);
        BT.toast("⚠ " + msg.bus + ": " + (msg.issue_text || "Issue reported"), "danger", 20000);
        break;
      case "trip_ended":
        remove(msg.trip_id);
        break;
      default:
        return;
    }
    renderList();
  }

  const socket = new BT.LiveSocket(cfg.wsPath, {
    onMessage: handle,
    onStatus: function (state) { BT.renderConn(connEl, state); },
  });

  // Fallback when WebSockets are blocked (some campus proxies do this).
  async function poll() {
    if (socket.isOpen) return;
    try {
      handle({ type: "snapshot", buses: await BT.api(cfg.liveUrl) });
    } catch (e) { /* retry next tick */ }
  }
  poll();
  setInterval(poll, 15000);

  // Keep "x min ago" and stale markers fresh.
  setInterval(function () {
    buses.forEach(refreshIcon);
    renderList();
  }, 10000);

  document.getElementById("fit-btn").addEventListener("click", fitAll);
  renderList();
})();
