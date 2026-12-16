/* SITRADO — gráficos del panel y de los reportes (Chart.js, datos en <script type="application/json">). */
(function () {
  "use strict";
  if (!window.Chart) return;

  var PALETA_ESTADOS = ["#0284c7", "#2563eb", "#d97706", "#7c3aed", "#16a34a", "#64748b", "#dc2626"];
  var VERDE = "#16a34a", NARANJA = "#f97316", ROJO = "#dc2626", AZUL = "#2563eb", TURQUESA = "#0e7490";
  var graficos = [];

  function leer(id) {
    var nodo = document.getElementById(id);
    return nodo ? JSON.parse(nodo.textContent) : null;
  }

  function colores() {
    var oscuro = document.documentElement.getAttribute("data-bs-theme") === "dark";
    return { texto: oscuro ? "#cbd5e1" : "#475569", rejilla: oscuro ? "rgba(148,163,184,0.15)" : "rgba(15,23,42,0.07)" };
  }

  function base() {
    var c = colores();
    Chart.defaults.font.family = getComputedStyle(document.body).fontFamily;
    Chart.defaults.color = c.texto;
    Chart.defaults.borderColor = c.rejilla;
    Chart.defaults.plugins.legend.labels.usePointStyle = true;
    Chart.defaults.plugins.legend.labels.boxWidth = 8;
    Chart.defaults.maintainAspectRatio = false;
  }

  function crear(id, config) {
    var lienzo = document.getElementById(id);
    if (!lienzo) return;
    graficos.push(new Chart(lienzo, config));
  }

  function panel() {
    var datos = leer("datos-panel");
    if (!datos) return;
    crear("grafEstados", {
      type: "doughnut",
      data: { labels: datos.estados.labels, datasets: [{ data: datos.estados.values, backgroundColor: PALETA_ESTADOS, borderWidth: 0, hoverOffset: 6 }] },
      options: { cutout: "68%", plugins: { legend: { position: "right" } } },
    });
    crear("grafOficinas", {
      type: "bar",
      data: {
        labels: datos.oficinas.labels,
        datasets: [
          { label: "En plazo", data: datos.oficinas.en_plazo, backgroundColor: VERDE, borderRadius: 6 },
          { label: "Por vencer", data: datos.oficinas.por_vencer, backgroundColor: NARANJA, borderRadius: 6 },
          { label: "Vencidos", data: datos.oficinas.vencido, backgroundColor: ROJO, borderRadius: 6 },
        ],
      },
      options: { scales: { x: { stacked: true, grid: { display: false } }, y: { stacked: true, beginAtZero: true, ticks: { precision: 0 } } } },
    });
    crear("grafTendencia", {
      type: "line",
      data: {
        labels: datos.tendencia.labels,
        datasets: [
          { label: "Ingresados", data: datos.tendencia.ingresos, borderColor: AZUL, backgroundColor: "rgba(37,99,235,0.12)", fill: true, tension: 0.35, pointRadius: 0, borderWidth: 2 },
          { label: "Resueltos", data: datos.tendencia.resueltos, borderColor: TURQUESA, backgroundColor: "rgba(14,116,144,0.08)", fill: true, tension: 0.35, pointRadius: 0, borderWidth: 2 },
        ],
      },
      options: { interaction: { mode: "index", intersect: false }, scales: { x: { grid: { display: false }, ticks: { maxTicksLimit: 10 } }, y: { beginAtZero: true, ticks: { precision: 0 } } } },
    });
  }

  function reporte() {
    var datos = leer("datos-reporte");
    if (!datos || !datos.labels.length) return;
    crear("grafReporte", {
      type: "bar",
      data: { labels: datos.labels, datasets: [{ label: datos.serie, data: datos.values, backgroundColor: TURQUESA, borderRadius: 6, maxBarThickness: 34 }] },
      options: { indexAxis: "y", plugins: { legend: { display: false } }, scales: { x: { beginAtZero: true, grid: { color: colores().rejilla } }, y: { grid: { display: false } } } },
    });
  }

  function dibujar() {
    graficos.forEach(function (g) { g.destroy(); });
    graficos = [];
    base();
    panel();
    reporte();
  }

  dibujar();
  document.addEventListener("sitrado:tema", dibujar);
})();
