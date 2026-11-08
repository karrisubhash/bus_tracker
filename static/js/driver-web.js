/* Driver web mode: track from the browser while this page stays open.
 * The Android app is more reliable (keeps working with the screen off). */
(function () {
  "use strict";
  const cfg = BT.config();
  const h = BT.h;
  const API = cfg.api;
  const $ = function (id) { return document.getElementById(id); };

  const setupView = $("setup-view");
  const tripView = $("trip-view");
  const busSelect = $("bus");
  const routeSelect = $("route");
  const statusEl = $("tracking-status");
  const detailEl = $("tracking-detail");
  const issueBox = $("issue-box");

  let trip = null;
  let options = { buses: [], routes: [] };
  let watchId = null;
  let flushTimer = null;
  let wakeLock = null;
  let queue = [];
  let lastSent = null;
  let lastFix = null;
  let sending = false;

  // ---------------------------------------------------------------- setup

  async function init() {
    if (!("geolocation" in navigator)) {
      statusEl.textContent = "This browser cannot share location.";
      return;
    }
    try {
      const [trips, opts] = await Promise.all([BT.api(API + "driver/trips/"), BT.api(API + "driver/options/")]);
      options = opts;
      fillOptions(trips.scheduled);
      if (trips.ongoing) startTracking(trips.ongoing);
      else showSetup();
    } catch (e) {
      BT.toast(e.message, "danger");
    }
  }

  function fillOptions(scheduled) {
    busSelect.replaceChildren(h("option", { value: "" }, "Choose bus…"));
    options.buses.forEach(function (b) {
      busSelect.append(h("option", { value: b.id, disabled: b.busy }, b.registration_no + (b.name ? " — " + b.name : "") + (b.busy ? " (on a trip)" : "")));
    });
    routeSelect.replaceChildren(h("option", { value: "" }, "Choose route…"));
    options.routes.forEach(function (r) { routeSelect.append(h("option", { value: r.id }, r.name)); });
    const list = $("scheduled-list");
    list.replaceChildren();
    (scheduled || []).forEach(function (t) {
      list.append(h("button", { type: "button", class: "btn btn-secondary btn-block", onclick: function () { start({ trip_id: t.id }); } },
        "Start scheduled trip #" + t.id + ": " + t.bus.registration_no + " · " + t.route.name));
    });
    try {
      const last = JSON.parse(localStorage.getItem("bt-driver-last") || "{}");
      if (last.bus_id) busSelect.value = last.bus_id;
      if (last.route_id) routeSelect.value = last.route_id;
    } catch (e) { /* storage unavailable */ }
  }

  busSelect.addEventListener("change", function () {
    const bus = options.buses.find(function (b) { return String(b.id) === busSelect.value; });
    if (bus && bus.default_route_id) routeSelect.value = bus.default_route_id;
  });

  $("start-form").addEventListener("submit", function (e) {
    e.preventDefault();
    if (!busSelect.value || !routeSelect.value) { BT.toast("Choose a bus and a route.", "danger"); return; }
    const choice = { bus_id: Number(busSelect.value), route_id: Number(routeSelect.value) };
    try { localStorage.setItem("bt-driver-last", JSON.stringify(choice)); } catch (err) { /* ignore */ }
    start(choice);
  });

  async function start(body) {
    try {
      startTracking(await BT.api(API + "driver/trips/start/", { method: "POST", body: body }));
    } catch (e) {
      BT.toast(e.message, "danger");
    }
  }

  function showSetup() {
    setupView.classList.remove("hidden");
    tripView.classList.add("hidden");
  }

  // ---------------------------------------------------------------- tracking

  function startTracking(t) {
    trip = t;
    setupView.classList.add("hidden");
    tripView.classList.remove("hidden");
    $("trip-title").textContent = t.bus.registration_no + " · " + t.route.name;
    renderIssue();
    if (watchId === null) {
      watchId = navigator.geolocation.watchPosition(onFix, onGeoError, { enableHighAccuracy: true, maximumAge: 3000, timeout: 20000 });
    }
    clearInterval(flushTimer);
    flushTimer = setInterval(flush, cfg.pingIntervalMs);
    requestWakeLock();
    renderStatus();
  }

  function stopTracking() {
    if (watchId !== null) navigator.geolocation.clearWatch(watchId);
    watchId = null;
    clearInterval(flushTimer);
    if (wakeLock) wakeLock.release().catch(function () {});
    wakeLock = null;
    queue = [];
    trip = null;
  }

  function onFix(pos) {
    const c = pos.coords;
    lastFix = c;
    queue.push({
      lat: c.latitude, lon: c.longitude,
      speed: c.speed, heading: c.heading, accuracy: c.accuracy,
      recorded_at: pos.timestamp,
    });
    if (queue.length > 500) queue.splice(0, queue.length - 500);
    renderStatus();
  }

  function onGeoError(err) {
    const msg = err.code === 1 ? "Location permission denied. Allow location for this site in your browser settings." : "Waiting for GPS… (" + err.message + ")";
    statusEl.textContent = msg;
  }

  async function flush() {
    if (!trip || sending || !queue.length) return;
    sending = true;
    const batch = queue.splice(0, queue.length);
    try {
      await BT.api(API + "trips/" + trip.id + "/pings/", { method: "POST", body: { pings: batch } });
      lastSent = new Date().toISOString();
    } catch (e) {
      if (e.status === 409 || e.status === 403) {
        BT.toast(e.message, "danger", 10000);
        stopTracking();
        init();
      } else {
        queue = batch.concat(queue).slice(-500); // keep for retry
      }
    } finally {
      sending = false;
      renderStatus();
    }
  }

  async function requestWakeLock() {
    try {
      if ("wakeLock" in navigator && !document.hidden) wakeLock = await navigator.wakeLock.request("screen");
    } catch (e) { /* not supported / denied */ }
  }

  document.addEventListener("visibilitychange", function () {
    if (!document.hidden && trip) { requestWakeLock(); flush(); }
  });

  function renderStatus() {
    if (!trip) return;
    const ok = lastSent && BT.secondsSince(lastSent) < 30;
    statusEl.textContent = ok ? "● Sharing live location" : lastFix ? "Sending…" : "Waiting for GPS…";
    statusEl.style.color = ok ? "var(--success)" : "var(--warning)";
    BT.fill(detailEl, 
      h("div", null, "Last sent: " + (lastSent ? BT.timeAgo(lastSent) : "not yet")),
      lastFix ? h("div", null, "GPS accuracy: ±" + Math.round(lastFix.accuracy) + " m") : null,
      queue.length ? h("div", null, queue.length + " update(s) waiting to send") : null
    );
  }
  setInterval(renderStatus, 5000);

  // ---------------------------------------------------------------- issues / end

  function renderIssue() {
    issueBox.classList.toggle("hidden", !trip || !trip.has_issue);
    if (trip && trip.has_issue) issueBox.textContent = "Issue reported: " + trip.issue_text;
    $("resolve-btn").classList.toggle("hidden", !trip || !trip.has_issue);
  }

  $("report-btn").addEventListener("click", async function () {
    const text = window.prompt("Describe the issue (e.g. breakdown, heavy traffic, accident):", "Breakdown");
    if (text === null) return;
    try {
      const res = await BT.api(API + "trips/" + trip.id + "/report-issue/", { method: "POST", body: { issue: text } });
      trip = res.trip;
      renderIssue();
      BT.toast("Issue reported to the college.", "success");
    } catch (e) { BT.toast(e.message, "danger"); }
  });

  $("resolve-btn").addEventListener("click", async function () {
    try {
      const res = await BT.api(API + "trips/" + trip.id + "/resolve-issue/", { method: "POST" });
      trip = res.trip;
      renderIssue();
    } catch (e) { BT.toast(e.message, "danger"); }
  });

  $("end-btn").addEventListener("click", async function () {
    if (!window.confirm("End this trip and stop sharing location?")) return;
    await flush();
    try {
      await BT.api(API + "trips/" + trip.id + "/end/", { method: "POST" });
      stopTracking();
      BT.toast("Trip ended.", "success");
      init();
    } catch (e) { BT.toast(e.message, "danger"); }
  });

  window.addEventListener("beforeunload", function (e) {
    if (trip) { e.preventDefault(); e.returnValue = ""; }
  });

  init();
})();
