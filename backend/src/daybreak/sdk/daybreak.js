// Daybreak app SDK. Apps load this from /sdk/daybreak.js and never hold credentials:
// every call runs as the person viewing the app.
(function () {
  // Which app is this page? /apps/<app>/(live|slot/<n>|v/<n>)/... -> {app, where, n}; null elsewhere.
  function context() {
    const m = /^\/apps\/([^/]+)\/(live|slot|v)(?:\/(\d+))?\//.exec(location.pathname);
    return m ? { app: m[1], where: m[2], n: m[3] ? Number(m[3]) : 0 } : null;
  }

  async function call(path, body) {
    const ctx = context();
    const headers = ctx ? { "X-Daybreak-App": ctx.app + ":" + ctx.where + ":" + ctx.n } : {};
    if (body !== undefined) headers["Content-Type"] = "application/json";
    const res = await fetch(path, body === undefined ? { headers } : {
      method: "POST", headers, body: JSON.stringify(body),
    });
    const data = await res.json().catch(() => ({}));
    if (!res.ok) {
      const err = new Error(data.detail || ("Request failed: " + res.status));
      err.status = res.status;
      throw err;
    }
    return data;
  }

  function el(tag, attrs, children) {
    const ns = "http://www.w3.org/2000/svg";
    const node = document.createElementNS(ns, tag);
    for (const k in attrs || {}) node.setAttribute(k, attrs[k]);
    (children || []).forEach((c) => node.appendChild(typeof c === "string" ? document.createTextNode(c) : c));
    return node;
  }

  // Horizontal bar chart with a zero axis: barChart(container, ["EMEA", ...], [123, -4, ...], {format, color})
  // Negative values are drawn left of the axis in a different colour, so bar length and direction are honest.
  function barChart(container, labels, values, opts) {
    const fmt = (opts && opts.format) || ((v) => Number(v).toLocaleString());
    const nums = values.map(Number);
    const width = container.clientWidth || 600, row = 28, labelW = 140, pad = 80;
    const pos = Math.max(0, ...nums), neg = Math.max(0, ...nums.map((v) => -v));
    const span = Math.max(1, pos + neg), plot = width - labelW - pad;
    const zero = labelW + (plot * neg) / span;
    const svg = el("svg", { width, height: labels.length * row + 8, role: "img" });
    svg.appendChild(el("line", { x1: zero, x2: zero, y1: 0, y2: labels.length * row + 8, stroke: "#9aa3b5" }));
    labels.forEach((label, i) => {
      const v = nums[i], w = Math.max(2, (plot * Math.abs(v)) / span), y = i * row + 4;
      const x = v < 0 ? zero - w : zero;
      svg.appendChild(el("text", { x: labelW - 8, y: y + 17, "text-anchor": "end", "font-size": 13, fill: "currentColor" }, [String(label)]));
      svg.appendChild(el("rect", { x, y, width: w, height: row - 8, rx: 3,
        fill: v < 0 ? "#c2412d" : (opts && opts.color) || "#4f6bed" }));
      svg.appendChild(el("text", { x: v < 0 ? x - 6 : x + w + 6, y: y + 17, "text-anchor": v < 0 ? "end" : "start",
        "font-size": 12, fill: "currentColor" }, [fmt(v)]));
    });
    container.replaceChildren(svg);
    return svg;
  }

  window.daybreak = {
    me: () => call("/api/me"),
    datasets: () => call("/api/data/datasets"),
    describe: (dataset) => call("/api/data/describe/" + encodeURIComponent(dataset)),
    // query("sales_orders", {filters, groupBy, metrics, orderBy, limit}) -> {columns, rows, row_count, row_filter}
    query: (dataset, q) => call("/api/data/query", Object.assign({ dataset }, q || {})),
    // call("slack-read", "list_my_channels", {}) runs a read-only tool from the app's recipe, as the viewer.
    call: (server, tool, args) => {
      const ctx = context();
      if (!ctx) {
        const err = new Error("daybreak.call works only inside a Daybreak app");
        err.status = 400;
        return Promise.reject(err);
      }
      return call("/api/apps/" + encodeURIComponent(ctx.app) + "/call",
        { where: ctx.where, n: ctx.n, server, tool, args: args || {} });
    },
    _context: context,
    barChart,
  };
  // Apps built before the rename use window.vibe (and load /sdk/vibe.js, served as an alias).
  window.vibe = window.daybreak;
})();
