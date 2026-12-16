/* SITRADO — comportamiento de la interfaz (sin scripts en línea: compatible con CSP). */
(function () {
  "use strict";

  var $ = function (sel, ctx) { return (ctx || document).querySelector(sel); };
  var $$ = function (sel, ctx) { return Array.prototype.slice.call((ctx || document).querySelectorAll(sel)); };

  /* --- Tema claro / oscuro --------------------------------------------- */
  function aplicarTema(tema, guardar) {
    document.documentElement.setAttribute("data-bs-theme", tema);
    if (guardar) {
      try { localStorage.setItem("sitrado-tema", tema); } catch (e) { /* almacenamiento no disponible */ }
    }
    $$("[data-theme-icon]").forEach(function (icono) {
      icono.className = tema === "dark" ? "bi bi-sun" : "bi bi-moon-stars";
    });
    document.dispatchEvent(new CustomEvent("sitrado:tema", { detail: tema }));
  }
  $$("[data-theme-toggle]").forEach(function (btn) {
    btn.addEventListener("click", function () {
      var actual = document.documentElement.getAttribute("data-bs-theme");
      aplicarTema(actual === "dark" ? "light" : "dark", true);
    });
  });
  aplicarTema(document.documentElement.getAttribute("data-bs-theme") || "light");

  /* --- Barra lateral en móviles ------------------------------------------ */
  var sidebar = $("#sidebar");
  $$("[data-sidebar-toggle]").forEach(function (btn) {
    btn.addEventListener("click", function () { sidebar && sidebar.classList.toggle("show"); });
  });
  var backdrop = $(".sidebar-backdrop");
  if (backdrop) backdrop.addEventListener("click", function () { sidebar.classList.remove("show"); });

  /* --- Filas clicables ---------------------------------------------------- */
  $$("tr[data-href]").forEach(function (fila) {
    fila.classList.add("row-link");
    fila.addEventListener("click", function (ev) {
      if (ev.target.closest("a, button, input, select, form")) return;
      window.location.href = fila.getAttribute("data-href");
    });
  });

  /* --- Mensajes que se ocultan solos ------------------------------------- */
  $$(".toast-stack .alert[data-autohide]").forEach(function (alerta) {
    setTimeout(function () {
      if (window.bootstrap) bootstrap.Alert.getOrCreateInstance(alerta).close();
    }, 6500);
  });

  /* --- Confirmación de acciones sensibles --------------------------------- */
  var modalConfirm = $("#modalConfirmar");
  var formularioPendiente = null;
  $$("form[data-confirm]").forEach(function (form) {
    form.addEventListener("submit", function (ev) {
      if (form.dataset.confirmado === "1" || !modalConfirm || !window.bootstrap) return;
      ev.preventDefault();
      formularioPendiente = form;
      $("#modalConfirmarTexto").textContent = form.getAttribute("data-confirm");
      bootstrap.Modal.getOrCreateInstance(modalConfirm).show();
    });
  });
  var btnConfirmar = $("#modalConfirmarAceptar");
  if (btnConfirmar) {
    btnConfirmar.addEventListener("click", function () {
      if (!formularioPendiente) return;
      formularioPendiente.dataset.confirmado = "1";
      bootstrap.Modal.getOrCreateInstance(modalConfirm).hide();
      if (formularioPendiente.requestSubmit) formularioPendiente.requestSubmit(); else formularioPendiente.submit();
    });
  }

  /* --- Evitar doble envío -------------------------------------------------- */
  $$("form").forEach(function (form) {
    form.addEventListener("submit", function (ev) {
      if (ev.defaultPrevented) return;
      var boton = form.querySelector("button[type=submit][data-loading]");
      if (boton) {
        setTimeout(function () {
          boton.disabled = true;
          boton.innerHTML = '<span class="spinner-border spinner-border-sm me-2" aria-hidden="true"></span>' + boton.getAttribute("data-loading");
        }, 0);
      }
    });
  });

  /* --- Zona de carga de archivos -------------------------------------------- */
  var EXT_PERMITIDAS = ["pdf", "png", "jpg", "jpeg", "docx"];
  var MAX_BYTES = 10 * 1024 * 1024;
  $$("[data-dropzone]").forEach(function (zona) {
    var input = zona.querySelector("input[type=file]");
    var lista = $(zona.getAttribute("data-dropzone"));
    function pintar() {
      if (!lista) return;
      lista.innerHTML = "";
      var total = 0;
      Array.prototype.forEach.call(input.files, function (f) {
        total += f.size;
        var ext = (f.name.split(".").pop() || "").toLowerCase();
        var valido = EXT_PERMITIDAS.indexOf(ext) !== -1;
        var li = document.createElement("li");
        li.innerHTML = '<i class="bi ' + (valido ? "bi-file-earmark-check text-success" : "bi-file-earmark-x text-danger") + '"></i>';
        var nombre = document.createElement("span");
        nombre.textContent = f.name + " · " + (f.size / 1024).toFixed(1) + " KB" + (valido ? "" : " (formato no permitido)");
        li.appendChild(nombre);
        lista.appendChild(li);
      });
      if (total > MAX_BYTES) {
        var aviso = document.createElement("li");
        aviso.className = "text-danger fw-semibold";
        aviso.textContent = "El total supera 10 MB; reduzca el tamaño de los archivos.";
        lista.appendChild(aviso);
      }
    }
    input.addEventListener("change", pintar);
    ["dragenter", "dragover"].forEach(function (evento) {
      zona.addEventListener(evento, function (ev) { ev.preventDefault(); zona.classList.add("dragover"); });
    });
    ["dragleave", "drop"].forEach(function (evento) {
      zona.addEventListener(evento, function () { zona.classList.remove("dragover"); });
    });
    zona.addEventListener("drop", function (ev) {
      ev.preventDefault();
      if (ev.dataTransfer && ev.dataTransfer.files.length) { input.files = ev.dataTransfer.files; pintar(); }
    });
  });

  /* --- Medidor de contraseña ------------------------------------------------- */
  $$("input[data-pw-meter]").forEach(function (input) {
    var barra = $(input.getAttribute("data-pw-meter"));
    var texto = $(input.getAttribute("data-pw-meter") + "-texto");
    input.addEventListener("input", function () {
      var v = input.value, puntos = 0;
      if (v.length >= 8) puntos++;
      if (v.length >= 12) puntos++;
      if (/[A-ZÁÉÍÓÚÑ]/.test(v) && /[a-záéíóúñ]/.test(v)) puntos++;
      if (/\d/.test(v)) puntos++;
      if (/[^A-Za-z0-9ÁÉÍÓÚáéíóúÑñ]/.test(v)) puntos++;
      var niveles = [["0%", "transparent", ""], ["25%", "#dc2626", "Débil"], ["45%", "#f97316", "Regular"],
        ["70%", "#eab308", "Aceptable"], ["85%", "#16a34a", "Fuerte"], ["100%", "#15803d", "Muy fuerte"]];
      var n = niveles[v ? Math.max(1, puntos) : 0];
      if (barra) { barra.style.width = n[0]; barra.style.background = n[1]; }
      if (texto) texto.textContent = n[2];
    });
  });

  /* --- Ficha TUPA dinámica en el registro de expedientes ----------------------- */
  var selTupa = $("select[data-tupa-info]");
  if (selTupa) {
    var panel = $(selTupa.getAttribute("data-tupa-info"));
    var actualizarTupa = function () {
      var op = selTupa.options[selTupa.selectedIndex];
      if (!panel) return;
      if (!op || !op.value) { panel.classList.add("d-none"); return; }
      panel.classList.remove("d-none");
      $("[data-f=plazo]", panel).textContent = op.dataset.plazo + " días hábiles";
      $("[data-f=costo]", panel).textContent = "S/ " + Number(op.dataset.costo).toFixed(2);
      $("[data-f=oficina]", panel).textContent = op.dataset.oficina;
      $("[data-f=calificacion]", panel).textContent = op.dataset.calificacion;
      var lista = $("[data-f=requisitos]", panel);
      lista.innerHTML = "";
      (op.dataset.requisitos || "").split(";").forEach(function (r) {
        if (!r.trim()) return;
        var li = document.createElement("li");
        li.textContent = r.trim();
        lista.appendChild(li);
      });
    };
    selTupa.addEventListener("change", actualizarTupa);
    actualizarTupa();
  }

  /* --- Modalidad presencial/virtual (mesa de partes) ----------------------- */
  $$("[data-toggle-target]").forEach(function (control) {
    var aplicar = function () {
      var objetivo = $(control.getAttribute("data-toggle-target"));
      if (!objetivo) return;
      var activo = control.type === "checkbox" ? control.checked : control.value === control.getAttribute("data-toggle-value");
      objetivo.classList.toggle("d-none", !activo);
    };
    control.addEventListener("change", aplicar);
    aplicar();
  });

  /* --- Formularios de edición en ventanas modales (administración) ---------- */
  $$("[data-edit]").forEach(function (btn) {
    btn.addEventListener("click", function () {
      var datos = JSON.parse(btn.getAttribute("data-edit"));
      var modal = $(btn.getAttribute("data-bs-target"));
      if (!modal) return;
      var form = modal.querySelector("form");
      form.reset();
      Object.keys(datos).forEach(function (clave) {
        var campo = form.querySelector("[name=" + clave + "]");
        if (campo) campo.value = datos[clave] === null ? "" : datos[clave];
      });
      var titulo = modal.querySelector("[data-modal-title]");
      if (titulo) titulo.textContent = datos.id ? titulo.getAttribute("data-editar") : titulo.getAttribute("data-nuevo");
      var pass = form.querySelector("[data-pass-hint]");
      if (pass) pass.textContent = datos.id ? "Déjelo vacío para conservar la contraseña actual." : "Mínimo 8 caracteres, con letras y números.";
    });
  });

  /* --- Credenciales de demostración en el inicio de sesión ------------------ */
  $$("[data-fill-user]").forEach(function (btn) {
    btn.addEventListener("click", function () {
      $("#identificador").value = btn.getAttribute("data-fill-user");
      $("#password").value = btn.getAttribute("data-fill-pass");
      $("#password").focus();
    });
  });

  /* --- Copiar al portapapeles ------------------------------------------------- */
  $$("[data-copy]").forEach(function (btn) {
    btn.addEventListener("click", function () {
      if (!navigator.clipboard) return;
      navigator.clipboard.writeText(btn.getAttribute("data-copy")).then(function () {
        var original = btn.innerHTML;
        btn.innerHTML = '<i class="bi bi-check2"></i> Copiado';
        setTimeout(function () { btn.innerHTML = original; }, 1600);
      });
    });
  });

  /* --- Mostrar/ocultar contraseña ---------------------------------------------- */
  $$("[data-toggle-password]").forEach(function (btn) {
    btn.addEventListener("click", function () {
      var input = $(btn.getAttribute("data-toggle-password"));
      var visible = input.type === "text";
      input.type = visible ? "password" : "text";
      btn.innerHTML = visible ? '<i class="bi bi-eye"></i>' : '<i class="bi bi-eye-slash"></i>';
      btn.setAttribute("aria-label", visible ? "Mostrar contraseña" : "Ocultar contraseña");
    });
  });

  /* --- Contador de caracteres ---------------------------------------------------- */
  $$("[data-maxlength-counter]").forEach(function (campo) {
    var contador = $(campo.getAttribute("data-maxlength-counter"));
    var actualizar = function () { contador.textContent = campo.value.length + "/" + campo.getAttribute("maxlength"); };
    campo.addEventListener("input", actualizar);
    actualizar();
  });

  /* --- Activar la pestaña de acción indicada en la URL ----------------------------- */
  if (/^#[\w-]+$/.test(window.location.hash) && window.bootstrap) {
    var pestana = document.querySelector('[data-bs-target="' + window.location.hash + '"]');
    if (pestana) bootstrap.Tab.getOrCreateInstance(pestana).show();
  }
})();
