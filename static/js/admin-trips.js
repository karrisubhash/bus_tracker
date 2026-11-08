/* College admin: searchable, paginated trip history. */
(function () {
  "use strict";
  const cfg = BT.config();
  const h = BT.h;
  const tz = cfg.timezone;

  const form = document.getElementById("filters");
  const body = document.getElementById("trip-rows");
  const info = document.getElementById("page-info");
  const prev = document.getElementById("prev");
  const next = document.getElementById("next");
  const routeSelect = form.elements.route;
  let page = 1;
  let loading = false;

  cfg.routes.forEach(function (r) { routeSelect.append(h("option", { value: r.id }, r.name)); });

  const STATUS_LABEL = { ongoing: "Ongoing", scheduled: "Scheduled", completed: "Completed", cancelled: "Cancelled" };

  function duration(start, end) {
    if (!start) return "—";
    const ms = (end ? new Date(end) : new Date()) - new Date(start);
    if (ms < 0) return "—";
    const m = Math.round(ms / 60000);
    return m < 60 ? m + " min" : Math.floor(m / 60) + " h " + (m % 60) + " min";
  }

  function row(t) {
    return h(
      "tr",
      { class: t.has_issue ? "row-issue" : "" },
      h("td", null, h("a", { href: cfg.adminTripUrl.replace("{id}", t.id) }, "#" + t.id)),
      h("td", null, h("strong", null, t.bus.registration_no), t.bus.name ? h("div", { class: "small muted" }, t.bus.name) : null),
      h("td", null, t.route.name),
      h("td", null, t.driver ? t.driver.name : "—", t.driver && t.driver.phone ? h("div", { class: "small muted" }, t.driver.phone) : null),
      h("td", null, h("span", { class: "badge badge-" + t.status }, STATUS_LABEL[t.status] || t.status)),
      h("td", null, BT.fmtDateTime(t.start_time, tz)),
      h("td", null, BT.fmtDateTime(t.end_time, tz)),
      h("td", null, duration(t.start_time, t.end_time)),
      h("td", null, t.issue_text ? h("span", { class: t.has_issue ? "badge badge-issue" : "small muted" }, (t.has_issue ? "⚠ " : "") + t.issue_text) : "—")
    );
  }

  async function load() {
    if (loading) return;
    loading = true;
    const params = new URLSearchParams();
    new FormData(form).forEach(function (value, key) { if (value) params.set(key, value); });
    params.set("page", page);
    try {
      const data = await BT.api(cfg.tripsUrl + "?" + params.toString());
      if (!data.results.length) {
        body.replaceChildren(h("tr", null, h("td", { colspan: 9, class: "empty" }, "No trips match these filters.")));
      } else {
        body.replaceChildren.apply(body, data.results.map(row));
      }
      const pages = Math.max(1, Math.ceil(data.count / 50));
      info.textContent = data.count + " trips · page " + page + " of " + pages;
      prev.disabled = !data.previous;
      next.disabled = !data.next;
    } catch (e) {
      if (e.status === 404 && page > 1) { page = 1; loading = false; return load(); }
      body.replaceChildren(h("tr", null, h("td", { colspan: 9, class: "empty" }, e.message)));
    } finally {
      loading = false;
    }
  }

  let debounce;
  form.addEventListener("input", function () {
    clearTimeout(debounce);
    debounce = setTimeout(function () { page = 1; load(); }, 300);
  });
  form.addEventListener("submit", function (e) { e.preventDefault(); page = 1; load(); });
  prev.addEventListener("click", function () { if (page > 1) { page--; load(); } });
  next.addEventListener("click", function () { page++; load(); });

  load();
  setInterval(function () { if (page === 1 && !document.hidden) load(); }, 30000);
})();
