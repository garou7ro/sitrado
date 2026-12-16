/* Aplica el tema guardado antes del primer pintado para evitar parpadeos. */
(function () {
  try {
    var guardado = localStorage.getItem("sitrado-tema");
    var oscuro = guardado ? guardado === "dark" : window.matchMedia("(prefers-color-scheme: dark)").matches;
    document.documentElement.setAttribute("data-bs-theme", oscuro ? "dark" : "light");
  } catch (e) {
    document.documentElement.setAttribute("data-bs-theme", "light");
  }
})();
