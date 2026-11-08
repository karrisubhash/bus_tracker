/* Student: where is my bus, and when will it reach my stop? */
(function () {
  "use strict";
  const cfg = BT.config();
  const h = BT.h;
  const tz = cfg.org && cfg.org.timezone;
  const map = BT.makeMap("map", cfg);
  const route = cfg.route;
  const myStop = cfg.stop;

  const el = {
    eta: document.getElementById("eta"),
    status: document.getElementById("status"),
    meta: document.getElementById("meta"),
    issue: document.getElementById("issue"),
    conn: document.getElementById("conn-status"),
    centerBus: document.getElementById("center-bus"),
    centerStop: document.getElementById("center-stop"),
  };

  let path = null;
  const bounds = [];

  // ---------------------------------------------------------------- route + stops

  if (route) {
    if (route.path.length >= 2) {
      L.polyline(route.path, { color: "#2563eb", weight: 5, opacity: 0.6 }).addTo(map);
      path = BT.buildPath(route.path);
      route.path.forEach(function (p) { bounds.push(p); });
    }
    route.stops.forEach(function (s) {
      const mine = myStop && s.id === myStop.id;
      L.circleMarker([s.lat, s.lon], {
        radius: mine ? 9 : 5,
        color: mine ? "#15803d" : "#1d4ed8",
        weight: mine ? 4 : 2,
        fillColor: mine ? "#22c55e" : "#fff",
        fillOpacity: 1,
      })
        .bindTooltip(BT.text((mine ? "Your stop: " : "") + s.name + (s.scheduled_time ? " · " + s.scheduled_time : "")), { permanent: mine })
        .addTo(map);
      bounds.push([s.lat, s.lon]);
    });
    if (cfg.org && cfg.org.campus) bounds.push([cfg.org.campus.lat, cfg.org.campus.lon]);
    if (bounds.length > 1) map.fitBounds(L.latLngBounds(bounds).pad(0.15), { maxZoom: 15 });
  }

  // ---------------------------------------------------------------- buses on my route

  const buses = new Map(); // trip_id -> { data, marker, speeds: [] }

  function smoothedSpeed(entry) {
    if (!entry.speeds.length) return null;
    return entry.speeds.reduce(function (a, b) { return a + b; }, 0) / entry.speeds.length;
  }

  function estimate(entry) {
    const d = entry.data;
    if (!myStop || d.lat === null || d.lat === undefined) return null;
    return BT.estimateArrival(path, [d.lat, d.lon], [myStop.lat, myStop.lon], smoothedSpeed(entry));
  }

  /** With several buses on one route, show the next one that hasn't passed the stop. */
  function primaryBus() {
    const list = Array.from(buses.values());
    if (!list.length) return null;
    const located = list.filter(function (e) { return e.data.lat !== null && e.data.lat !== undefined; });
    if (!located.length) return list[0];
    if (!myStop) return located[0];
    const upcoming = located
      .map(function (e) { return { e: e, est: estimate(e) }; })
      .filter(function (x) { return x.est && !x.est.passed; })
      .sort(function (a, b) { return a.est.meters - b.est.meters; });
    return upcoming.length ? upcoming[0].e : located[0];
  }

  function upsert(d) {
    let entry = buses.get(d.trip_id);
    if (!entry) {
      entry = { data: {}, marker: null, speeds: [] };
      buses.set(d.trip_id, entry);
    }
    Object.assign(entry.data, d);
    if (typeof d.speed === "number" && isFinite(d.speed)) {
      entry.speeds.push(d.speed);
      if (entry.speeds.length > 8) entry.speeds.shift();
    }
    const data = entry.data;
    if (data.lat !== null && data.lat !== undefined) {
      const state = data.has_issue ? "issue" : BT.secondsSince(data.updated_at) > cfg.staleSeconds ? "stale" : "";
      if (!entry.marker) {
        entry.marker = L.marker([data.lat, data.lon], { icon: BT.busIcon(state), title: data.bus, zIndexOffset: 500 })
          .addTo(map)
          .bindTooltip(BT.text(data.bus), { permanent: true, direction: "top", offset: [0, -20], className: "bus-label" });
        if (buses.size === 1 && !route) map.setView([data.lat, data.lon], 15);
      } else {
        BT.animateMarker(entry.marker, [data.lat, data.lon]);
        entry.marker.setIcon(BT.busIcon(state));
      }
    }
  }

  function remove(tripId) {
    const entry = buses.get(tripId);
    if (!entry) return;
    if (entry.marker) map.removeLayer(entry.marker);
    buses.delete(tripId);
  }

  // ---------------------------------------------------------------- bottom sheet

  function setEta(big, small) {
    BT.fill(el.eta, big, small ? h("small", null, " " + small) : null);
  }

  function render() {
    el.issue.classList.add("hidden");
    if (!route) {
      setEta("No route", "");
      el.status.textContent = "You haven't been assigned a bus route yet.";
      BT.fill(el.meta, "Please contact your college transport office.");
      return;
    }
    const entry = primaryBus();
    if (!entry) {
      setEta("—", "");
      el.status.textContent = "No bus is running on " + route.name + " right now.";
      BT.fill(el.meta, 
        myStop ? h("span", null, "Your stop: " + myStop.name) : null,
        myStop && myStop.scheduled_time ? h("span", null, "Usual pickup " + myStop.scheduled_time) : null
      );
      return;
    }
    const d = entry.data;
    const others = buses.size - 1;
    if (d.has_issue) {
      el.issue.textContent = "⚠ Driver reported: " + (d.issue_text || "an issue") + ". Your bus may be delayed.";
      el.issue.classList.remove("hidden");
    }
    if (d.lat === null || d.lat === undefined) {
      setEta("Starting…", "");
      el.status.textContent = "Bus " + d.bus + " has started. Waiting for its location…";
      BT.fill(el.meta);
      return;
    }
    const stale = BT.secondsSince(d.updated_at) > cfg.staleSeconds;
    const est = estimate(entry);
    if (!myStop) {
      setEta("On the way", "");
    } else if (est.passed) {
      setEta("Passed", "your stop");
    } else if (est.meters < 150) {
      setEta("Arriving", "now");
    } else {
      const mins = Math.max(1, Math.round(est.minutes));
      setEta("~" + mins + " min", (est.meters / 1000).toFixed(1) + " km away");
    }
    el.status.textContent = stale
      ? "Bus " + d.bus + " · signal lost, last seen " + BT.timeAgo(d.updated_at)
      : "Bus " + d.bus + " · " + (d.route || route.name);
    const speed = BT.kmh(d.speed);
    BT.fill(el.meta, 
      h("span", null, "Updated " + BT.timeAgo(d.updated_at)),
      speed !== null ? h("span", null, speed + " km/h") : null,
      myStop ? h("span", null, "Stop: " + myStop.name) : null,
      d.started_at ? h("span", null, "Left at " + BT.fmtTime(d.started_at, tz)) : null,
      others > 0 ? h("span", null, "+" + others + " more bus" + (others > 1 ? "es" : "") + " on this route") : null
    );
  }

  // ---------------------------------------------------------------- live data

  function handle(msg) {
    switch (msg.type) {
      case "snapshot": {
        const live = new Set(msg.buses.map(function (b) { return b.trip_id; }));
        Array.from(buses.keys()).forEach(function (id) { if (!live.has(id)) remove(id); });
        msg.buses.forEach(upsert);
        break;
      }
      case "trip_started":
        upsert(msg);
        BT.toast("🚌 Your bus " + msg.bus + " has started.", "success");
        break;
      case "bus_location":
      case "issue_resolved":
        upsert(msg);
        break;
      case "issue_reported":
        upsert(msg);
        BT.toast("⚠ " + msg.bus + ": " + (msg.issue_text || "Issue reported"), "danger", 15000);
        break;
      case "trip_ended":
        remove(msg.trip_id);
        break;
      default:
        return;
    }
    render();
  }

  const socket = new BT.LiveSocket(cfg.wsPath, {
    onMessage: handle,
    onStatus: function (state) { BT.renderConn(el.conn, state); },
  });

  async function poll() {
    if (socket.isOpen || !route) return;
    try {
      const data = await BT.api(cfg.myBusUrl);
      handle({ type: "snapshot", buses: data.trips || [] });
    } catch (e) {
      if (e.status === 404) handle({ type: "snapshot", buses: [] });
    }
  }
  poll();
  setInterval(poll, 15000);
  setInterval(render, 5000);

  el.centerBus.addEventListener("click", function () {
    const entry = primaryBus();
    if (entry && entry.marker) map.setView(entry.marker.getLatLng(), 16);
    else BT.toast("No bus location yet.");
  });
  el.centerStop.addEventListener("click", function () {
    if (myStop) map.setView([myStop.lat, myStop.lon], 16);
    else BT.toast("No stop assigned. Ask your transport office.");
  });
  if (!myStop) el.centerStop.classList.add("hidden");

  render();
})();
