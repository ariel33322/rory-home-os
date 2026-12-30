(() => {
  const $ = (s) => document.querySelector(s);
  const view = $("#view");
  let csrf = "", panelStatus = {}, active = "Inicio", home = {};
  const names = [
    "Inicio",
    "Inteligencia artificial",
    "Voz y activación",
    "Personalidad",
    "Memoria",
    "Notificaciones",
    "Pantalla",
    "Red y dispositivos",
    "Seguridad",
    "Actualizaciones",
    "Sistema",
  ];
  const icons = [
    "house",
    "brain-circuit",
    "audio-lines",
    "fingerprint",
    "database",
    "bell-ring",
    "monitor",
    "network",
    "shield-check",
    "cloud-download",
    "settings",
  ];
  async function api(path, data, method = "POST") {
    const r = await fetch(path, {
      method,
      headers: {
        "Content-Type": "application/json",
        ...(csrf ? { "X-CSRF-Token": csrf } : {}),
      },
      body: data ? JSON.stringify(data) : undefined,
    });
    let j;
    try {
      j = await r.json();
    } catch {
      throw Error("Respuesta inválida del servidor");
    }
    if (r.status === 401 && csrf) {
      csrf = "";
      active = "Inicio";
      render();
      throw Error("Sesión caducada");
    }
    if (!r.ok) {
      throw Error(
        ({
          too_many_attempts: `Demasiados intentos. Espera ${
            j.retry_after || 300
          } segundos.`,
        })[j.error] || j.error || `Error HTTP ${r.status}`,
      );
    }
    return j;
  }
  const card = (t, x) => `<article class="card"><h3>${t}</h3>${x}</article>`;
  const escapeHtml = (value) =>
    String(value ?? "").replaceAll("&", "&amp;").replaceAll("<", "&lt;")
      .replaceAll('"', "&quot;");
  function range(k, label, value, min = 0, max = 100) {
    const attrs = 'min="' + min + '" max="' + max + '" value="' +
      escapeHtml(value) + '"';
    return `<div class="range"><label for="slider-${k}">${label}</label><input type="range" id="slider-${k}" ${attrs}><input aria-label="${label}" type="number" name="${k}" required ${attrs}></div>`;
  }
  function field(k, l, v = "", type = "text", opts) {
    if (
      opts && opts.length === 2 &&
      opts.some((x) =>
        /^(Encendida|Apagada|Encendido|Apagado|Activadas|Desactivadas|Encendidos|Apagados)$/
          .test(x)
      )
    ) {
      const on = /Encendid|Activad/.test(v);
      return `<label class="switch-row">${l}<input class="toggle" type="checkbox" name="${k}" value="${
        opts.find((x) => /^Encendid/.test(x))
      }" data-off="${opts.find((x) => /^Apagad/.test(x))}" ${
        on ? "checked" : ""
      } aria-label="${l}"></label>`;
    }
    if (opts) {
      return `<label>${l}<select name="${k}">${
        opts.map((x) => `<option ${x === v ? "selected" : ""}>${x}</option>`)
          .join("")
      }</select></label>`;
    }
    return `<label>${l}<input name="${k}" type="${type}" value="${
      escapeHtml(v)
    }"></label>`;
  }
  function formHtml(fields, title = "Guardar") {
    return `<form id="cfg">${fields}<button class="primary" type="submit">${title}</button><span id="saved" class="saved" aria-live="polite"></span></form>`;
  }
  function nav() {
    document.body.classList.toggle("authenticated", !!csrf);
    if (!csrf) return;
    $("#nav").innerHTML = names.map((n, i) =>
      `<button class="${
        n === active ? "active" : ""
      }"><img class="nav-icon" src="/icons/${
        icons[i]
      }.svg" alt="">${n}</button>`
    ).join("");
    [...$("#nav").children].forEach((b, i) =>
      b.onclick = () => {
        active = names[i];
        $("#side").classList.remove("open");
        render();
      }
    );
  }
  let revision = 0;
  async function render() {
    const ticket = ++revision;
    window.scrollTo(0, 0);
    try {
      await draw(ticket);
    } catch (error) {
      if (ticket === revision) {
        view.innerHTML = card("Error del panel", escapeHtml(error.message));
      }
    }
  }
  async function draw(ticket) {
    nav();
    $("#title").textContent = active;
    $("#logout").hidden = !csrf;
    if (!csrf) {
      view.innerHTML = panelStatus.initialized
        ? `<article class="card"><h2>Iniciar sesión</h2><form id="login">${
          field("user", "Usuario")
        }${
          field("password", "Contraseña", "", "password")
        }<button class="primary">Entrar</button><p id="err" class="danger"></p></form></article>`
        : `<article class="card"><h2>Crear administrador</h2><p>Código provisional de laboratorio: <b>${panelStatus.presence_code}</b></p><form id="setup">${
          field("user", "Usuario")
        }${
          field("password", "Contraseña (12 caracteres mínimo)", "", "password")
        }${field("confirm", "Confirmar contraseña", "", "password")}${
          field("presence", "Código físico")
        }<button class="primary">Crear cuenta</button><p id="err" class="danger"></p></form></article>`;
      $("#nav").replaceChildren();
      const f = $("form");
      f.onsubmit = async (e) => {
        e.preventDefault();
        try {
          const j = await api(
            panelStatus.initialized ? "/api/login" : "/api/setup",
            Object.fromEntries(new FormData(f)),
          );
          csrf = j.csrf;
          panelStatus.initialized = true;
          history.replaceState({}, "", j.redirect || "/");
          render();
        } catch (x) {
          $("#err").textContent = x.message;
        }
      };
      return;
    }
    view.textContent = "Cargando…";
    const c = await api("/api/config", null, "GET");
    if (ticket !== revision) return;
    if (active === "Inicio" || active === "Sistema") {
      const info = await api("/api/home", null, "GET");
      if (ticket !== revision) return;
      home = info;
    }
    let html = "";
    if (active === "Inicio") {
      html = `<div class="grid">${
        card(
          "Estado del laboratorio",
          `<p>Conexión del panel: <b>local</b></p><p>Servicios Rory: pendientes de integración</p><p>CPU: ${
            home.cpu_count ?? "—"
          } núcleos disponibles en este host</p><p>RAM total host: ${
            home.memory_bytes
              ? Math.round(home.memory_bytes / 1048576) + " MiB"
              : "—"
          }</p><p>Almacenamiento: ${
            home.disk_free
              ? Math.round(home.disk_free / 1073741824) + " GiB libres"
              : "—"
          }</p><p>Temperatura: no consultada. Sin dato del Echo.</p><p>Versión objetivo: 0.3.1 (laboratorio)</p>`,
        )
      }</div>`;
    }
    if (active === "Inteligencia artificial") {
      html = card(
        active,
        formHtml(
          field("provider", "Proveedor", c.provider || "Ollama", "text", [
            "OpenAI",
            "Claude",
            "Gemini",
            "DeepSeek",
            "Groq",
            "Ollama",
            "API personalizada",
          ]) + field("model", "Modelo", c.model) +
            field("endpoint", "URL servidor", c.endpoint) +
            field(
              "api_key",
              "Nueva clave API (solo reemplazo)",
              "",
              "password",
            ) + field("limit", "Límite de consumo", c.limit) +
            `<button type="button" id="aitest">Probar conexión (simulada)</button><p>Personalidad y memoria se guardan aparte.</p>`,
        ),
      );
    }
    if (active === "Voz y activación") {
      html = card(
        active,
        formHtml(
          field("wake", "Activación", c.wake || "Rory", "text", [
            "Rory",
            "Armidel",
            "Ambas",
          ]) +
            range(
              "umbral_rory",
              "Sensibilidad Rory",
              c.umbral_rory || 80,
              50,
              99,
            ) +
            range(
              "umbral_armidel",
              "Sensibilidad Armidel",
              c.umbral_armidel || 80,
              50,
              99,
            ) + range("volumen", "Volumen", c.volumen || 40) +
            range(
              "velocidad",
              "Velocidad de voz",
              c.velocidad || 100,
              70,
              130,
            ) + range("espera", "Tiempo de espera (s)", c.espera || 15, 5, 60) +
            field(
              "eco_db",
              "Bloqueo por altavoz (dBFS)",
              c.eco_db || "-60",
              "text",
              ["-80", "-70", "-60", "-50", "-40", "-30", "Apagado"],
            ) +
            field("aec", "Cancelación de eco", c.aec || "Apagada", "text", [
              "Apagada",
              "Encendida",
            ]) +
            field("ruido", "Reducción de ruido", c.ruido || "Apagada", "text", [
              "Apagada",
              "Encendida",
            ]) +
            "<p>El interruptor físico conserva prioridad. Parámetros de laboratorio hasta integrar rory-hw.</p>",
        ),
      );
    }
    if (active === "Personalidad") {
      const defs = {
        analitica: ["Capacidad analítica", 95],
        curiosidad: ["Curiosidad", 90],
        humor: ["Humor", 80],
        sarcasmo: ["Sarcasmo", 65],
        afecto: ["Afecto", 75],
        picardia: ["Picardía", 70],
        formalidad: ["Formalidad", 30],
        iniciativa: ["Iniciativa", 80],
        expresividad: ["Expresividad", 85],
        paciencia: ["Paciencia", 85],
      };
      html = card(
        active,
        formHtml(
          Object.entries(defs).map(([k, [l, d]]) =>
            range(k, l, c.personality_values?.[k] ?? d)
          ).join("") +
            '<button type="button" id="restore">Restaurar personalidad original</button>',
        ),
      );
    }
    if (active === "Memoria") {
      html = card(
        active,
        `<label>Buscar recuerdos<input id="memsearch" type="search" placeholder="Filtrar por texto"></label><form id="mem"><label>Recuerdo<textarea name="text" required maxlength="2000"></textarea></label><button class="primary">Añadir recuerdo</button><button type="button" id="export">Exportar JSON</button><label>Importar JSON<input id="import" type="file" accept="application/json"></label></form><div id="memlist"></div>`,
      );
    }
    if (active === "Notificaciones") {
      html = card(
        active,
        formHtml(
          ["Codex", "Claude Code", "Antigravity"].map((x) =>
            field("notify_" + x, x, c["notify_" + x] || "Activadas", "text", [
              "Activadas",
              "Silenciosas",
              "Desactivadas",
            ])
          ).join("") +
            field(
              "priority",
              "Prioridad mínima",
              c.priority || "Normal",
              "text",
              ["Baja", "Normal", "Alta"],
            ) +
            field(
              "notify_sound",
              "Sonido",
              c.notify_sound || "Encendido",
              "text",
              ["Encendido", "Apagado"],
            ) +
            field(
              "notify_voice",
              "Avisos por voz",
              c.notify_voice || "Apagados",
              "text",
              ["Encendidos", "Apagados"],
            ) + "<p>Historial de notificaciones: integración pendiente.</p>",
        ),
      );
    }
    if (active === "Pantalla") {
      html = card(
        active,
        formHtml(
          range("brightness", "Brillo", c.brightness || 50) +
            field(
              "screen_timeout",
              "Apagado automático",
              c.screen_timeout || "Nunca",
              "text",
              ["Nunca", "1 min", "5 min", "15 min"],
            ) +
            field(
              "clock_format",
              "Formato reloj",
              c.clock_format || "24 horas",
              "text",
              ["24 horas", "12 horas"],
            ) +
            field(
              "night_mode",
              "Modo nocturno",
              c.night_mode || "Apagado",
              "text",
              ["Apagado", "Encendido"],
            ) +
            field(
              "notify_screen",
              "Durante notificaciones",
              c.notify_screen || "Encender",
              "text",
              ["Encender", "Mantener"],
            ),
        ),
      );
    }
    if (active === "Red y dispositivos") {
      html = card(
        active,
        `<p>Dirección del laboratorio: localhost</p><p>Vinculación de dispositivos: pendiente.</p><p>Autorización y revocación: pendientes de integrar con el Echo.</p>`,
      );
    }
    if (active === "Seguridad") {
      html = card(
        "Cuenta y sesiones",
        `<form id="pw">${
          field("current", "Contraseña actual", "", "password")
        }${
          field(
            "password",
            "Nueva contraseña (12 caracteres mínimo)",
            "",
            "password",
          )
        }${
          field("confirm", "Confirmar contraseña", "", "password")
        }<button class="primary">Cambiar contraseña</button><p role="status"></p></form><p>Sesión actual válida una hora. Recuperación física: preparada, integración pendiente.</p>`,
      );
    }
    if (active === "Actualizaciones") {
      html = card(
        "Actualizaciones",
        `<p>Versión laboratorio: 0.3.1</p>${
          formHtml(
            field(
              "update_channel",
              "Canal",
              c.update_channel || "stable",
              "text",
              ["stable", "beta"],
            ),
          )
        }<button disabled>Buscar en GitHub (pendiente)</button><label>Firmware firmado<input type="file" disabled></label><p>Sin escrituras de firmware. Verificación y reversión pendientes.</p>`,
      );
    }
    if (active === "Sistema") {
      html = card(
        active,
        `<p>Host: ${home.host || "—"} · ${
          home.system || "—"
        }</p><p>Servicios y registros: integración pendiente.</p><p>Respaldo de laboratorio: ${location.pathname}</p>`,
      );
    }
    view.innerHTML = html;
    const f = $("#cfg");
    for (const row of view.querySelectorAll(".range")) {
      const [slider, num] = row.querySelectorAll("input");
      slider.oninput = () => num.value = slider.value;
      num.oninput = () => {
        if (num.validity.valid) slider.value = num.value;
      };
    }
    if (f) {
      f.onsubmit = async (e) => {
        e.preventDefault();
        try {
          let d = Object.fromEntries(new FormData(f));
          for (const toggle of f.querySelectorAll(".toggle")) {
            d[toggle.name] = toggle.checked ? toggle.value : toggle.dataset.off;
          }
          if (active === "Personalidad") {
            d = {
              personality_values: Object.fromEntries(
                Object.entries(d).map(([k, v]) => [k, Number(v)]),
              ),
            };
          }
          await api("/api/config", d);
          const msg = f.querySelector("#saved");
          msg.textContent = "Guardado correctamente";
          setTimeout(() => msg.textContent = "", 2500);
        } catch (x) {
          alert(x.message);
        }
      };
    }
    if ($("#aitest")) {
      $("#aitest").onclick = async () => {
        const r = await api("/api/ai-test", {});
        alert(r.message);
      };
    }
    if ($("#restore")) {
      $("#restore").onclick = async () => {
        const d = {
          personality_values: {
            analitica: 95,
            curiosidad: 90,
            humor: 80,
            sarcasmo: 65,
            afecto: 75,
            picardia: 70,
            formalidad: 30,
            iniciativa: 80,
            expresividad: 85,
            paciencia: 85,
          },
        };
        await api("/api/config", d);
        render();
      };
    }
    if ($("#mem")) {
      const list = c.memory_items ?? [];
      const box = $("#memlist");
      const renderMemories = (query = "") => {
        const filtered = list.filter((x) =>
          x.text.toLowerCase().includes(query.toLowerCase())
        );
        box.innerHTML = `<p>${filtered.length} recuerdos</p>` +
          filtered.map((x) =>
            `<article class="card"><textarea data-id="${escapeHtml(x.id)}">${
              escapeHtml(x.text)
            }</textarea><button data-save="${
              escapeHtml(x.id)
            }">Editar</button><button data-del="${
              escapeHtml(x.id)
            }">Eliminar</button></article>`
          ).join("");
      };
      renderMemories();
      $("#memsearch").oninput = (e) => renderMemories(e.target.value);
      $("#mem").onsubmit = async (e) => {
        e.preventDefault();
        await api("/api/memories", Object.fromEntries(new FormData(e.target)));
        render();
      };
      $("#export").onclick = () => {
        const a = document.createElement("a");
        a.href = URL.createObjectURL(
          new Blob([JSON.stringify(list)], { type: "application/json" }),
        );
        a.download = "rory-memorias.json";
        a.click();
      };
      $("#import").onchange = async (e) => {
        const items = JSON.parse(await e.target.files[0].text());
        await api("/api/memories/import", { items });
        render();
      };
      box.onclick = async (e) => {
        const b = e.target;
        if (b.dataset.del && confirm("¿Eliminar este recuerdo?")) {
          await api("/api/memories/delete", { id: b.dataset.del });
        } else if (b.dataset.save) {
          await api("/api/memories", {
            id: b.dataset.save,
            text: b.closest("article").querySelector("textarea").value,
          });
        } else return;
        render();
      };
    }

    if ($("#pw")) {
      $("#pw").onsubmit = async (e) => {
        e.preventDefault();
        const form = e.currentTarget, msg = form.querySelector("p");
        try {
          await api("/api/password", Object.fromEntries(new FormData(form)));
          form.reset();
          msg.textContent = "Contraseña actualizada";
        } catch (err) {
          msg.textContent = err.message;
        }
      };
    }
  }
  async function boot() {
    try {
      panelStatus = await api("/api/status", null, "GET");
      if (typeof panelStatus.initialized !== "boolean") {
        throw Error("Respuesta de estado incompleta");
      }
      csrf = panelStatus.csrf || "";
      await render();
    } catch (e) {
      view.innerHTML =
        `<article class="card danger"><h2>Error del panel</h2><p>${e.message}</p></article>`;
    }
  }
  async function logout() {
    await api("/api/logout", {}).catch(() => {});
    csrf = "";
    active = "Inicio";
    render();
  }
  $("#logout").onclick = logout;
  $("#menu").onclick = () => $("#side").classList.toggle("open");
  window.addEventListener("unhandledrejection", (e) => alert(e.reason.message));
  document.addEventListener("keydown", (e) => {
    if (e.key === "Escape") $("#side").classList.remove("open");
  });
  $("main").addEventListener("click", (e) => {
    if (!e.target.closest("#menu")) $("#side").classList.remove("open");
  });
  boot();
})();
