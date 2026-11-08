/* College admin dashboard: headline numbers + buses with issues. */
(function () {
  "use strict";
  const cfg = BT.config();
  const h = BT.h;

  async function loadStats() {
    try {
      const s = await BT.api(cfg.statsUrl);
      Object.keys(s).forEach(function (key) {
        const node = document.querySelector('[data-stat="' + key + '"]');
        if (node) node.textContent = s[key];
      });
      document.querySelector('[data-stat-card="open_issues"]').classList.toggle("is-alert", s.open_issues > 0);
      document.getElementById("no-route-warning").classList.toggle("hidden", !s.students_without_route);
    } catch (e) {
      BT.toast(e.message, "danger");
    }
  }

  async function loadIssues() {
    const list = document.getElementById("issue-list");
    try {
      const buses = (await BT.api(cfg.liveUrl)).filter(function (b) { return b.has_issue; });
      if (!buses.length) {
        list.replaceChildren(h("p", { class: "muted" }, "No open issues. 👍"));
        return;
      }
      list.replaceChildren.apply(list, buses.map(function (b) {
        return h("div", { class: "alert alert-error" },
          h("strong", null, b.bus + " · " + (b.route || "")), h("div", null, b.issue_text || "Issue reported"),
          h("div", { class: "small" }, "Driver: " + (b.driver || "—") + " · updated " + BT.timeAgo(b.updated_at)));
      }));
    } catch (e) { /* stats toast already shown */ }
  }

  function refresh() {
    if (document.hidden) return;
    loadStats();
    loadIssues();
  }
  refresh();
  setInterval(refresh, 30000);
})();
