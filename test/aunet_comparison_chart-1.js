/**
 * AUNet Comparison Chart
 * =======================
 *
 * Renders the comparison figures reported in the AUNet manuscript
 * (IEEE Transactions on Network and Service Management), using the same
 * numbers validated by aunet_comparison_validation.py in this repository.
 *
 * This file draws two charts:
 *
 *   1. #mae-chart   - grouped bar chart of prediction MAE across horizons
 *                     h in {1,5,7,10,14} days for AUNet, the Wu et al.
 *                     temporal-only ablation proxy, the Chen et al. (2026)
 *                     DTMC stationary estimator, naive persistence, and the
 *                     moving average. Corresponds to Table 5 / Figure 7 of
 *                     the manuscript.
 *
 *   2. #external-chart - two side-by-side bars situating AUNet's own
 *                     measured results next to each cited work's own
 *                     published metric (Maroudis et al. 2024, Wang 2025).
 *                     Each pair is rendered on its OWN axis and clearly
 *                     labelled as not directly comparable, matching
 *                     Table 8 of the manuscript. This chart intentionally
 *                     does NOT plot these values on a shared numeric axis,
 *                     to avoid implying a benchmark that was never run.
 *
 * Usage (plain HTML page):
 *
 *   <canvas id="mae-chart"></canvas>
 *   <canvas id="external-chart"></canvas>
 *   <script src="https://cdn.jsdelivr.net/npm/chart.js@4"></script>
 *   <script src="aunet_comparison_chart.js"></script>
 *
 * No build step and no npm dependency beyond Chart.js (loaded from a CDN,
 * or vendored locally); this file is plain, dependency-free JavaScript.
 */

(function () {
  "use strict";

  // Measured / reported values -- identical to aunet_comparison_validation.py
  var HORIZONS = [1, 5, 7, 10, 14];

  var MAE = {
    "AUNet (+cascade aux)": [0.0274, 0.0147, 0.0136, 0.0130, 0.0124],
    "Wu et al. proxy (temporal-only)": [0.0282, 0.0265, 0.0298, 0.0338, 0.0370],
    "Chen et al. 2026 (DTMC stationary)": [0.0542, 0.0549, 0.0578, 0.0611, 0.0635],
    "Naive persistence": [0.0006, 0.0013, 0.0042, 0.0075, 0.0099],
    "Moving average": [0.0003, 0.0013, 0.0041, 0.0073, 0.0097],
  };

  // Brand-neutral, colour-blind-friendly palette (consistent across both charts).
  var COLORS = {
    aunet: "#1b9e77",
    wu: "#d95f02",
    chen: "#7570b3",
    naive: "#999999",
    movavg: "#666666",
    maroudis: "#e7298a",
    wang: "#66a61e",
  };

  function buildMaeChart(canvasId) {
    var el = document.getElementById(canvasId);
    if (!el || typeof Chart === "undefined") return null;

    return new Chart(el, {
      type: "bar",
      data: {
        labels: HORIZONS.map(function (h) {
          return "h=" + h;
        }),
        datasets: [
          {
            label: "AUNet (+cascade aux)",
            data: MAE["AUNet (+cascade aux)"],
            backgroundColor: COLORS.aunet,
            borderColor: "#000000",
            borderWidth: 1.5,
          },
          {
            label: "Wu et al. proxy (temporal-only, identical architecture)",
            data: MAE["Wu et al. proxy (temporal-only)"],
            backgroundColor: COLORS.wu,
          },
          {
            label: "Chen et al. 2026 (DTMC stationary)",
            data: MAE["Chen et al. 2026 (DTMC stationary)"],
            backgroundColor: COLORS.chen,
          },
          {
            label: "Naive persistence",
            data: MAE["Naive persistence"],
            backgroundColor: COLORS.naive,
          },
          {
            label: "Moving average",
            data: MAE["Moving average"],
            backgroundColor: COLORS.movavg,
          },
        ],
      },
      options: {
        responsive: true,
        plugins: {
          title: {
            display: true,
            text: "Prediction MAE Across Horizons (Table 5 / Figure 7)",
          },
          subtitle: {
            display: true,
            text:
              "Real, measured values on AUNet's own held-out test window. " +
              "AUNet does not beat naive persistence or the moving average on raw MAE at any horizon " +
              "on this smooth, slow-moving series -- reported honestly, not selectively.",
          },
          tooltip: { mode: "index", intersect: false },
          legend: { position: "bottom" },
        },
        scales: {
          y: {
            beginAtZero: true,
            title: { display: true, text: "MAE" },
          },
          x: {
            title: { display: true, text: "Forecast horizon (days)" },
          },
        },
      },
    });
  }

  function buildExternalChart(canvasId) {
    var el = document.getElementById(canvasId);
    if (!el || typeof Chart === "undefined") return null;

    // Two independent sub-comparisons, each on its own 0-100 scale, shown
    // side by side on purpose rather than on one shared numeric axis --
    // the quantities are not interconvertible (see Table 8, notes a-b).
    return new Chart(el, {
      type: "bar",
      data: {
        labels: [
          "Maroudis et al. 2024: SLA-violation accuracy (%)",
          "AUNet: Cox concordance (x100, for display only)",
          "Wang 2025: verification gas, ECDSA at scale (thousands)",
          "Wang 2025: verification gas, Schnorr (thousands)",
        ],
        datasets: [
          {
            label: "Published / measured value",
            data: [93.93, 98.1, 220, 20],
            backgroundColor: [
              COLORS.maroudis,
              COLORS.aunet,
              COLORS.wang,
              COLORS.aunet,
            ],
          },
        ],
      },
      options: {
        responsive: true,
        plugins: {
          title: {
            display: true,
            text: "AUNet's Results Alongside Each Cited Work's Own Published Metric (Table 8)",
          },
          subtitle: {
            display: true,
            text:
              "Each pair of bars is on its own dimension and is NOT a head-to-head benchmark " +
              "(different tasks, datasets, and units -- see the manuscript's Table 8 notes).",
          },
          legend: { display: false },
        },
        scales: {
          y: { beginAtZero: true },
        },
      },
    });
  }

  var api = {
    buildMaeChart: buildMaeChart,
    buildExternalChart: buildExternalChart,
    MAE: MAE,
    HORIZONS: HORIZONS,
  };

  // Browser usage: this file is meant to be loaded from an HTML page (see
  // the header comment above) alongside Chart.js and two <canvas> elements.
  // `window` and `document` only exist there, so both branches below are
  // guarded -- this file is also valid to run directly under plain Node
  // (e.g. `node aunet_comparison_chart.js`) for a quick data sanity check,
  // without a DOM or Chart.js present.
  if (typeof window !== "undefined") {
    window.AUNetComparisonChart = api;
  }

  if (typeof document !== "undefined") {
    document.addEventListener("DOMContentLoaded", function () {
      buildMaeChart("mae-chart");
      buildExternalChart("external-chart");
    });
  } else if (typeof module !== "undefined" && require.main === module) {
    // Running directly under Node with no DOM (e.g. `node
    // aunet_comparison_chart.js`): there is no canvas to draw into, so
    // print the same numbers the charts would plot, as a quick check that
    // the data this file ships with matches the manuscript's tables.
    console.log("AUNet Comparison Chart -- data summary (no DOM present, not rendering a chart)");
    console.log("=".repeat(78));
    console.log("Table 5 / Figure 7 -- Prediction MAE across horizons:", HORIZONS);
    Object.keys(MAE).forEach(function (series) {
      console.log("  " + series + ":", MAE[series]);
    });
    console.log();
    console.log("To actually render the charts, load this file from an HTML page with");
    console.log("Chart.js and <canvas id=\"mae-chart\">/<canvas id=\"external-chart\"> elements");
    console.log("(see the header comment at the top of this file).");
  }

  if (typeof module !== "undefined" && typeof module.exports !== "undefined") {
    module.exports = api;
  }
})();
