// Panel v0.3.1 conectado al Echo. Solo aparece lo que el Echo sabe hacer de verdad.
(() => {
  const $ = (s) => document.querySelector(s);
  const view = $("#view");
  let csrf = "", panelStatus = {}, active = "Inicio", ocupado = false, recuperar = false;
  const secciones = {
    "Inicio": "house",
    "Inteligencia artificial": "brain-circuit",
    "Voz y activación": "audio-lines",
    "Personalidad": "fingerprint",
    "Pantalla": "monitor",
    "Bluetooth y música": "audio-lines",
    "Ubicación y hora": "map-pin",
    "Seguridad": "shield-check",
    "Actualizaciones": "cloud-download",
    "Sistema": "settings",
  };
  const names = Object.keys(secciones);
  const rasgos = {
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
  // Las IA que conversan por voz de verdad en el Echo. «modelo» es el que se usa si el campo queda vacío.
  const IAS = {
    gemini: {
      nombre: "Gemini Live, de Google", corto: "Gemini", modelo: "gemini-4-live", clave: "https://aistudio.google.com/apikey",
      voces: { Kore: "firme, la original de Armidel", Aoede: "ligera", Leda: "juvenil", Zephyr: "brillante", Callirrhoe: "tranquila", Autonoe: "brillante", Despina: "suave", Erinome: "clara", Laomedeia: "animada", Achernar: "suave", Gacrux: "madura", Pulcherrima: "directa", Vindemiatrix: "amable", Sulafat: "cálida", Puck: "animado", Charon: "informativo", Fenrir: "entusiasta", Orus: "firme", Enceladus: "susurrante", Iapetus: "claro", Umbriel: "tranquilo", Algieba: "suave", Algenib: "áspero", Rasalgethi: "informativo", Alnilam: "firme", Schedar: "parejo", Achird: "amistoso", Zubenelgenubi: "casual", Sadachbia: "vivaz", Sadaltager: "conocedor" },
    },
    openai: {
      nombre: "OpenAI Realtime", corto: "OpenAI", modelo: "gpt-realtime", clave: "https://platform.openai.com/api-keys",
      voces: { marin: "recomendada", cedar: "recomendada", coral: "", sage: "", shimmer: "", alloy: "", ash: "", ballad: "", echo: "", verse: "" },
    },
  };
  const MEXICO = [["America/Mexico_City", "Centro (Ciudad de México)"], ["America/Hermosillo", "Sonora (Hermosillo)"], ["America/Mazatlan", "Pacífico (Mazatlán, La Paz)"], ["America/Tijuana", "Noroeste (Tijuana)"], ["America/Cancun", "Sureste (Cancún)"], ["America/Chihuahua", "Chihuahua"], ["America/Ciudad_Juarez", "Ciudad Juárez"], ["America/Matamoros", "Frontera noreste (Matamoros)"]];
  const nombreZona = (z) => MEXICO.find(([k]) => k === z)?.[1] || z.replaceAll("_", " ");
  const horaEn = (z) => {
    try {
      return new Intl.DateTimeFormat("es-MX", { timeZone: z, weekday: "long", hour: "2-digit", minute: "2-digit" }).format(new Date());
    } catch {
      return "";
    }
  };
  const textoClima = (w) => w.ok ? `${Math.round(w.temp)} °C, ${w.desc.toLowerCase()}` : w.motivo || "Sin datos todavía";
  const opciones = (lista, v) => lista.map(([k, t]) => `<option value="${k}" ${k === v ? "selected" : ""}>${t}</option>`).join("");
  const SOLO_TEXTO = ["Claude", "DeepSeek", "Groq", "Ollama", "API personalizada"];
  async function api(path, data, method = "POST") {
    let r, j;
    try {
      r = await fetch(path, {
        method,
        cache: "no-store",
        headers: {
          "Content-Type": "application/json",
          ...(csrf ? { "X-CSRF-Token": csrf } : {}),
        },
        body: data ? JSON.stringify(data) : undefined,
      });
    } catch {
      throw Error("El Echo no responde. Revisa que esté encendido y en la misma red.");
    }
    try {
      j = await r.json();
    } catch {
      throw Error("Respuesta inválida del Echo");
    }
    if (r.status === 401 && csrf) {
      csrf = "";
      active = "Inicio";
      render();
      throw Error("La sesión caducó. Vuelve a entrar.");
    }
    if (!r.ok) {
      throw Error(
        j.error === "too_many_attempts"
          ? `Demasiados intentos. Espera ${j.retry_after || 300} segundos.`
          : j.error || `Error HTTP ${r.status}`,
      );
    }
    return j;
  }
  const card = (t, x) => `<article class="card"><h3>${t}</h3>${x}</article>`;
  const escapeHtml = (value) =>
    String(value ?? "").replaceAll("&", "&amp;").replaceAll("<", "&lt;")
      .replaceAll('"', "&quot;");
  const datos = (filas) =>
    `<dl>${filas.map(([a, b]) => `<dt>${a}</dt><dd>${escapeHtml(b)}</dd>`).join("")}</dl>`;
  function range(k, label, value, min = 0, max = 100) {
    const attrs = `min="${min}" max="${max}" value="${escapeHtml(value)}"`;
    return `<div class="range"><label for="slider-${k}">${label}</label><input type="range" id="slider-${k}" ${attrs}><input aria-label="${label}" type="number" name="${k}" required ${attrs}></div>`;
  }
  function field(k, l, v = "", type = "text", opts, extra = "") {
    if (opts) {
      return `<label>${l}<select name="${k}">${
        opts.map((x) => `<option ${x === v ? "selected" : ""}>${x}</option>`)
          .join("")
      }</select></label>`;
    }
    return `<label>${l}<input name="${k}" type="${type}" value="${escapeHtml(v)}" ${extra}></label>`;
  }
  const formHtml = (fields) =>
    `<form id="cfg">${fields}<button class="primary" type="submit">Guardar</button><span id="saved" class="saved" role="status"></span></form>`;
  function nav() {
    document.body.classList.toggle("authenticated", !!csrf);
    $("#logout").hidden = !csrf;
    if (!csrf) return $("#nav").replaceChildren();
    $("#nav").innerHTML = names.map((n) =>
      `<button class="${n === active ? "active" : ""}"><img class="nav-icon" src="/icons/${secciones[n]}.svg" alt="">${n}</button>`
    ).join("");
    [...$("#nav").children].forEach((b, i) =>
      b.onclick = () => {
        $("#side").classList.remove("open");
        if (ocupado) return;
        active = names[i];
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
      if (ticket === revision && csrf) {
        view.innerHTML = card("No se pudo cargar", `<p>${escapeHtml(error.message)}</p><button id="otra">Reintentar</button>`);
        $("#otra").onclick = render;
      }
    }
  }
  function entrada() {
    const crear = !panelStatus.initialized || recuperar;
    const clave = 'autocomplete="new-password" minlength="12" maxlength="128" required';
    const usuario = 'autocomplete="username" autocapitalize="none" maxlength="32" required';
    view.innerHTML = crear
      ? `<article class="card"><h2>${recuperar ? "Recuperar el acceso" : "Crear administrador"}</h2><p>Para confirmar que estás frente al Echo, pide un código: aparecerá en su pantalla durante tres minutos.</p><button type="button" id="codigo">Mostrar código en el Echo</button><p id="visto" role="status"></p><form id="setup">${
        field("user", "Usuario", "", "text", null, usuario)
      }${
        field("presence", "Código de la pantalla", "", "text", null, 'inputmode="numeric" autocomplete="off" required')
      }${
        field("password", "Contraseña (12 caracteres mínimo)", "", "password", null, clave)
      }${
        field("confirm", "Confirmar contraseña", "", "password", null, clave)
      }<button class="primary">${recuperar ? "Cambiar y entrar" : "Crear cuenta"}</button><p id="err" class="danger" role="alert"></p></form>${
        recuperar ? '<button type="button" id="cambia" class="enlace">Volver a iniciar sesión</button>' : ""
      }</article>`
      : `<article class="card"><h2>Iniciar sesión</h2><form id="login">${
        field("user", "Usuario", "", "text", null, usuario)
      }${
        field("password", "Contraseña", "", "password", null, 'autocomplete="current-password" required')
      }<button class="primary">Entrar</button><p id="err" class="danger" role="alert"></p></form><button type="button" id="cambia" class="enlace">Olvidé la contraseña</button></article>`;
    if ($("#cambia")) $("#cambia").onclick = () => { recuperar = !recuperar; render(); };
    if (crear) {
      $("#codigo").onclick = async () => {
        const v = $("#visto");
        try {
          await api("/api/codigo", {});
          v.className = "";
          v.textContent = "Mira la pantalla del Echo y escribe el código aquí.";
        } catch (x) {
          v.className = "danger";
          v.textContent = x.message;
        }
      };
    }
    const f = $("form");
    f.onsubmit = async (e) => {
      e.preventDefault();
      const b = f.querySelector(".primary");
      b.disabled = true;
      $("#err").textContent = "";
      try {
        const j = await api(crear ? "/api/setup" : "/api/login", Object.fromEntries(new FormData(f)));
        csrf = j.csrf;
        panelStatus.initialized = true;
        recuperar = false;
        history.replaceState({}, "", "/");
        render();
      } catch (x) {
        $("#err").textContent = x.message;
        b.disabled = false;
      }
    };
  }
  const tiempo = (s) => `${Math.floor(s / 3600)} h ${Math.floor(s / 60 % 60)} min`;
  async function draw(ticket) {
    nav();
    $("#title").textContent = active;
    if (!csrf) return entrada();
    view.textContent = "Cargando…";
    const [c, info] = await Promise.all([
      api("/api/config", null, "GET"),
      api("/api/estado", null, "GET"),
    ]);
    if (ticket !== revision) return;
    $("#pie").textContent = `Panel del Echo · ${info.version}`;
    let html = "";
    if (active === "Inicio") {
      html = `<div class="grid">${
        card("Estado del Echo", datos([
          ["Armidel", !c.voz ? "Sin voz ahora" : c.silencio ? "Micrófonos cortados con el botón" : !c.clave ? `Falta la clave de ${IAS[c.provider].corto}` : c.fase === 0 ? "Preparándose" : c.fase === 1 ? "Lista" : "En conversación"],
          ["Inteligencia artificial", IAS[c.provider].corto],
          ["Voz", c.tts === "local" ? "Del propio Echo" : c.ias[c.provider].voice],
          ...(c.problema ? [["Último problema", c.problema]] : []),
          ["Clima", c.clima.lugar ? `${c.clima.lugar}: ${textoClima(c.clima)}` : "Falta elegir la ubicación"],
          ["Bluetooth", !c.bt?.listo ? "No disponible" : c.bt.conectado ? `Conectado a ${c.bt.dispositivo || c.bt.mac}` : c.bt.emparejando ? "Visible para emparejar (Rory Echo)" : "Listo (sin teléfono conectado)"],
          ["Zona horaria", nombreZona(c.zona)],
          ["Volumen", c.volumen + " %"],
          ["Brillo", c.brightness + " %"],
          ["Encendido desde hace", tiempo(info.segundos)],
          ["Versión", info.version],
        ]))
      }</div>`;
    }
    if (active === "Inteligencia artificial") {
      html = (c.problema ? card("Último problema", `<p class="danger" role="status">${escapeHtml(c.problema)}</p>`) : "") +
        `<form id="cfg" class="partes">${
          card("Quién contesta", `<label>Proveedor de IA<select name="provider">${opciones(Object.entries(IAS).map(([k, x]) => [k, x.nombre]), c.provider)}<optgroup label="Todavía no: solo trabajan con texto">${
            SOLO_TEXTO.map((x) => `<option disabled>${x}</option>`).join("")
          }</optgroup></select></label><label>Modelo<input name="model" maxlength="64" autocomplete="off" autocapitalize="none" spellcheck="false" pattern="[A-Za-z0-9._:\\/\\-]*"></label><label><span id="rotulo"></span><input name="api_key" type="password" autocomplete="off" minlength="20" maxlength="230"></label><p class="nota" id="nota-ia"></p>`)
        }${
          card("Proveedor de voz", `<label>Quién pone la voz<select name="tts">${opciones([["online", "En línea: la voz de la IA"], ["local", "Local: el propio Echo"]], c.tts)}</select></label><div id="en-linea"><label>Voz<select name="voice"></select></label></div><div id="en-echo">${
            range("velocidad", "Velocidad", c.velocidad, 70, 150)
          }${range("tono", "Tono", c.tono, 70, 130)}</div><p class="nota" id="nota-voz"></p>`)
        }<button class="primary" type="submit">Guardar</button><span id="saved" class="saved" role="status"></span></form>`;
    }
    if (active === "Voz y activación") {
      html = card(active, formHtml(
        `<p>Palabra de activación: <b>Armidel</b></p>` +
          range("umbral_armidel", "Exigencia al reconocer «Armidel»", c.umbral_armidel, 50, 99) +
          range("volumen", "Volumen", c.volumen) +
          range("oido", "Tiempo máximo de escucha (s)", c.oido, 5, 30) +
          range("espera", "Espera de respuesta (s)", c.espera, 5, 60) +
          field("eco_db", "Ignorar activación si el altavoz pasa de (dBFS)", c.eco_db, "text", ["-80", "-70", "-60", "-50", "-40", "-30", "Apagado"]) +
          `<p class="nota">Si no te reconoce, baja la exigencia; si se activa por error, súbela. El valor original es 86. El botón físico de micrófono siempre manda.</p>`,
      ));
    }
    if (active === "Personalidad") {
      html = card(active, formHtml(
        Object.entries(rasgos).map(([k, [l, d]]) => range(k, l, c.personality_values?.[k] ?? d)).join("") +
          '<p class="nota">Se aplica desde la siguiente conversación.</p><button type="button" id="restore">Restaurar personalidad original</button>',
      ));
    }
    if (active === "Pantalla") {
      html = card(active, formHtml(range("brightness", "Brillo", c.brightness, 5)) +
        '<p class="nota">El fondo, el reloj y los widgets se cambian en la pantalla del Echo o desde la app Armidel.</p>');
    }
    if (active === "Bluetooth y música") {
      const bt = c.bt || { listo: false };
      const emp = bt.emparejados || [];
      const estadoBt = !bt.listo
        ? "No disponible en este equipo."
        : bt.conectado
        ? `Conectado a <b>${escapeHtml(bt.dispositivo || bt.mac)}</b>${bt.sonando ? " (reproduciendo)" : ""}`
        : bt.emparejando
        ? `Visible para emparejar como <b>Rory Echo</b> (${bt.restante || 0} s restantes).`
        : "Encendido, esperando un teléfono emparejado.";
      html = `<div class="columna">${
        card("Altavoz Bluetooth", `<p id="bt-estado" role="status">${estadoBt}</p>${
          bt.listo
            ? `<div style="display:flex;gap:.6rem;flex-wrap:wrap;margin:.8rem 0">` +
              `<button type="button" class="primary" id="bt-emp">${bt.emparejando ? "Cerrar emparejamiento" : "Emparejar teléfono (3 min)"}</button>` +
              (bt.conectado ? `<button type="button" id="bt-desc">Desconectar</button>` : "") +
              `</div>`
            : ""
        }<p class="nota">Úsalo para escuchar Amazon Music, Apple Music, YouTube o cualquier audio de tu teléfono en el Echo. También puedes decir «Armidel, activa el Bluetooth».</p>`)
      }${
        bt.listo
          ? card("Teléfonos emparejados", emp.length
              ? emp.map((d) => `<div style="display:flex;justify-content:space-between;align-items:center;gap:.6rem;padding:.4rem 0"><span><b>${escapeHtml(d.nombre)}</b> <small>(${escapeHtml(d.mac)})${d.conectado ? " · conectado" : ""}</small></span><button type="button" class="bt-olvidar" data-mac="${escapeHtml(d.mac)}">Olvidar</button></div>`).join("")
              : '<p class="nota">Todavía no hay ningún teléfono guardado. Toca «Emparejar teléfono» y busca <b>Rory Echo</b> en el Bluetooth de tu teléfono.</p>')
          : ""
      }${
        card("Spotify Connect", '<p>En el mismo Wi-Fi, abre Spotify en tu teléfono, toca el icono de dispositivos y elige <b>Rory Echo</b> (necesita Spotify Premium).</p>')
      }</div>`;
    }
    if (active === "Ubicación y hora") {
      const otras = (Intl.supportedValuesOf?.("timeZone") || []).filter((z) => !MEXICO.some(([k]) => k === z));
      if (!c.zona_auto && ![...otras, ...MEXICO.map(([k]) => k)].includes(c.zona)) otras.unshift(c.zona);
      const sel = c.zona_auto ? "auto" : c.zona;
      html = `<div class="columna">${
        card("Ubicación del clima", `<p id="sitio" role="status"></p><form id="busca"><label>Buscar ciudad<input name="q" type="search" minlength="2" maxlength="80" autocomplete="off" placeholder="Por ejemplo: Hermosillo" required></label><button class="primary">Buscar</button></form><p id="busca-dice" role="status"></p><div id="ciudades"></div><p class="nota">La búsqueda sale de este navegador hacia Open-Meteo. El Echo pide el clima con la ubicación aproximada, a cerca de 1 km.</p>`)
      }${
        card("Zona horaria", formHtml(`<label>Zona horaria del Echo<select name="zona"><option value="auto" ${sel === "auto" ? "selected" : ""}>Automática, según la ubicación</option><optgroup label="México">${opciones(MEXICO, sel)}</optgroup><optgroup label="Todas">${opciones(otras.map((z) => [z, nombreZona(z)]), sel)}</optgroup></select></label><p id="hora"></p><p class="nota">Cambia el reloj de la pantalla. Las alarmas conservan su hora: la de las 7:00 suena a las 7:00 de la zona nueva.</p>`))
      }</div>`;
    }
    if (active === "Seguridad") {
      const clave = 'autocomplete="new-password" minlength="12" maxlength="128" required';
      html = card("Cuenta y sesiones", `<p>Usuario: <b>${escapeHtml(c.usuario)}</b></p><form id="pw">${
        field("current", "Contraseña actual", "", "password", null, 'autocomplete="current-password" required')
      }${field("password", "Nueva contraseña (12 caracteres mínimo)", "", "password", null, clave)}${
        field("confirm", "Confirmar contraseña", "", "password", null, clave)
      }<button class="primary">Cambiar contraseña</button><p role="status"></p></form><p class="nota">Cada sesión dura una hora. Al cambiar la contraseña se cierran las demás. Si la olvidas, puedes recuperarla con un código en la pantalla del Echo.</p>`);
    }
    if (active === "Actualizaciones") {
      html = card(active, `<p>Versión instalada: <b>${escapeHtml(info.version)}</b></p><p>Elige el archivo <b>.rory</b> que preparó tu Dell. El Echo comprueba la firma, lo instala y se reinicia. Si la versión nueva no arranca, vuelve sola a la de ahora.</p><label>Archivo de actualización<input type="file" id="archivo" accept=".rory"></label><button class="primary" id="instalar" disabled>Instalar actualización</button><progress id="avance" max="100" value="0" hidden></progress><p id="dice" role="status"></p>`);
    }
    if (active === "Sistema") {
      html = card(active, datos([
        ["Sistema", info.sistema],
        ["Versión", info.version],
        ["Dirección", location.host],
        ["Encendido desde hace", tiempo(info.segundos)],
        ["Memoria libre", `${info.memoria} de ${info.memoria_total} MB`],
        ["Espacio libre para datos", `${info.disco} MB`],
      ]));
    }
    view.innerHTML = html;
    for (const row of view.querySelectorAll(".range")) {
      const [slider, num] = row.querySelectorAll("input");
      slider.oninput = () => num.value = slider.value;
      num.oninput = () => {
        if (num.validity.valid) slider.value = num.value;
      };
    }
    const f = $("#cfg");
    if (f && f.elements.provider) {
      const e = f.elements, nota = $("#nota-voz");
      const voz = () => {
        const local = e.tts.value === "local";
        $("#en-linea").hidden = local;
        $("#en-echo").hidden = !local;
        nota.textContent = local
          ? "Voz sintética en español de España: suena más robótica, pero también lee sin gastar las respuestas a tus órdenes. Para entenderte y contestar, la IA sigue necesitando internet."
          : e.provider.value === "gemini" && e.voice.value === "Kore"
          ? "Las respuestas al encender, apagar y poner alarmas ya están grabadas con Kore y no gastan tokens."
          : "Con esta voz, la IA también dice las respuestas cortas, así que gasta algunos tokens más: las grabaciones que no gastan son de Kore.";
      };
      const proveedor = () => {
        const x = IAS[e.provider.value], g = c.ias[e.provider.value];
        e.model.value = g.model;
        e.model.placeholder = `${x.modelo} (recomendado)`;
        e.api_key.value = "";
        e.api_key.required = !g.clave;
        $("#rotulo").textContent = g.clave ? `Nueva clave API de ${x.corto} (solo para reemplazarla)` : `Clave API de ${x.corto}`;
        $("#nota-ia").innerHTML = `${g.clave ? "Ya hay una clave guardada en el Echo; no se puede ver." : "Aún no hay clave de este proveedor."} Se consigue en <a href="${x.clave}" target="_blank" rel="noreferrer">${new URL(x.clave).host}</a>. El cambio vale desde la siguiente conversación.`;
        e.voice.innerHTML = opciones(Object.entries(x.voces).map(([k, d]) => [k, d ? `${k} · ${d}` : k]), g.voice);
        voz();
      };
      e.provider.onchange = proveedor;
      e.tts.onchange = e.voice.onchange = voz;
      proveedor();
    }
    if ($("#busca")) ubicacion(c, ticket);
    if (f) {
      f.onsubmit = async (e) => {
        e.preventDefault();
        const msg = f.querySelector("#saved"), b = f.querySelector(".primary");
        b.disabled = true;
        try {
          const d = Object.fromEntries(new FormData(f));
          await api("/api/config", active === "Personalidad" ? { personality_values: d } : d);
          if (d.provider) {
            const g = c.ias[d.provider];
            Object.assign(g, { model: d.model, voice: d.voice, clave: g.clave || !!d.api_key });
            f.elements.provider.onchange();
          }
          if (d.zona) {
            const n = await api("/api/config", null, "GET");
            Object.assign(c, { zona: n.zona, zona_auto: n.zona_auto });
            f.elements.zona.onchange();
          }
          msg.className = "saved";
          msg.textContent = "Guardado en el Echo";
          setTimeout(() => msg.textContent = "", 3000);
        } catch (x) {
          msg.className = "danger";
          msg.textContent = x.message;
        }
        b.disabled = false;
      };
    }
    if ($("#restore")) {
      $("#restore").onclick = () => {
        for (const [k, [, d]] of Object.entries(rasgos)) {
          f.elements[k].value = d;
          $(`#slider-${k}`).value = d;
        }
        f.requestSubmit();
      };
    }
    if ($("#pw")) {
      $("#pw").onsubmit = async (e) => {
        e.preventDefault();
        const form = e.currentTarget, msg = form.querySelector("p");
        try {
          await api("/api/password", Object.fromEntries(new FormData(form)));
          form.reset();
          msg.className = "bien";
          msg.textContent = "Contraseña actualizada";
        } catch (err) {
          msg.className = "danger";
          msg.textContent = err.message;
        }
      };
    }
    if ($("#archivo")) actualizar(info);
    if ($("#bt-emp")) {
      const hazBt = async (accion) => {
        try {
          await api("/api/config", { bt: accion });
          setTimeout(render, 600);
        } catch (x) {
          $("#bt-estado").className = "danger";
          $("#bt-estado").textContent = x.message;
        }
      };
      $("#bt-emp").onclick = () => hazBt(c.bt?.emparejando ? "cerrar" : "emparejar");
      if ($("#bt-desc")) $("#bt-desc").onclick = () => hazBt("desconectar");
      for (const b of view.querySelectorAll(".bt-olvidar")) {
        b.onclick = () => hazBt(`olvidar:${b.dataset.mac}`);
      }
    }
  }
  function ubicacion(c, ticket) {
    const busca = $("#busca"), dice = $("#busca-dice"), lista = $("#ciudades"), zona = $("#cfg").elements.zona;
    const di = (t, clase = "") => { dice.className = clase; dice.textContent = t; };
    const pinta = () => {
      $("#sitio").innerHTML = c.clima.lugar ? `<b>${escapeHtml(c.clima.lugar)}</b> · ${escapeHtml(textoClima(c.clima))}` : "Todavía no hay ninguna elegida.";
    };
    const hora = zona.onchange = () => {
      const z = zona.value === "auto" ? c.zona_auto ? c.zona : "" : zona.value;
      $("#hora").textContent = z ? `${nombreZona(z)}: ${horaEn(z)}` : "Se usará la zona de la ubicación del clima.";
    };
    const elige = async (x) => {
      const botones = lista.querySelectorAll("button");
      botones.forEach((b) => b.disabled = true);
      di("Guardando…");
      try {
        await api("/api/config", { lugar: x });
        lista.replaceChildren();
        busca.reset();
        di(`Guardada: ${x.n}. Pidiendo el clima…`);
        for (let i = 0; i < 20; i++) { // el Echo tarda unos segundos en preguntar
          await new Promise((r) => setTimeout(r, 2000));
          if (ticket !== revision) return;
          Object.assign(c, await api("/api/config", null, "GET"));
          if (ticket !== revision) return;
          pinta();
          hora();
          if (c.clima.lugar === x.n && c.clima.ok) return di("Listo: el clima ya es el de esa ciudad.", "bien");
        }
        di(`La ubicación quedó guardada, pero el clima aún no llega. ${c.clima.motivo}`, "danger");
      } catch (e) {
        if (ticket !== revision) return;
        di(e.message, "danger");
        botones.forEach((b) => b.disabled = false);
      }
    };
    busca.onsubmit = async (e) => {
      e.preventDefault();
      const q = busca.elements.q.value.trim(), b = busca.querySelector("button");
      if (q.length < 2) return;
      b.disabled = true;
      lista.replaceChildren();
      di("Buscando…");
      try {
        const r = await fetch(`https://geocoding-api.open-meteo.com/v1/search?${new URLSearchParams({ name: q, count: 10, language: "es", format: "json" })}`, { credentials: "omit", signal: AbortSignal.timeout(10000) });
        if (!r.ok) throw Error();
        const hay = (await r.json()).results || [];
        if (ticket !== revision) return;
        di(hay.length ? "Toca la tuya:" : "No encontré ninguna. Prueba solo con el nombre de la ciudad, sin el estado.");
        for (const p of hay) {
          const partes = [...new Set([p.name, p.admin1, p.country_code === "MX" ? "" : p.country].filter(Boolean))];
          while (partes.length > 1 && new TextEncoder().encode(partes.join(", ")).length > 63) partes.splice(1, 1);
          const o = document.createElement("button");
          o.type = "button";
          o.textContent = [...new Set([p.name, p.admin1, p.country].filter(Boolean))].join(", ");
          o.onclick = () => elige({ n: partes.join(", "), lat: p.latitude, lon: p.longitude });
          lista.append(o);
        }
      } catch {
        if (ticket === revision) di("No se pudo buscar. Este teléfono o computadora necesita internet; también puedes elegir la ciudad en el Echo, en Ajustes › Clima.", "danger");
      }
      b.disabled = false;
    };
    pinta();
    hora();
  }
  function actualizar(info) {
    const archivo = $("#archivo"), boton = $("#instalar"), avance = $("#avance"), dice = $("#dice");
    const di = (t, c = "") => { dice.className = c; dice.textContent = t; };
    const libre = () => {
      ocupado = false;
      avance.hidden = true;
      archivo.disabled = false;
      boton.disabled = !archivo.files.length;
    };
    const mira = async () => {
      try {
        return await (await fetch("/api/estado", { cache: "no-store", signal: AbortSignal.timeout(4000) })).json();
      } catch {
        return null;
      }
    };
    const espera = async (nueva, antes) => {
      const fin = Date.now() + 300000;
      di("Instalada. El Echo se está reiniciando…");
      while (Date.now() < fin) {
        await new Promise((r) => setTimeout(r, 3000));
        const e = await mira();
        if (e && e.segundos < antes) {
          if (e.version === nueva) di(`Listo: el Echo ya funciona con la versión ${nueva}. Vuelve a iniciar sesión.`, "bien");
          else di(`El Echo volvió a la versión ${e.version}: la ${nueva} no arrancó.`, "danger");
          return libre();
        }
      }
      di("El Echo no responde en esta dirección. Mírala en su pantalla.", "danger");
      libre();
    };
    archivo.onchange = libre;
    boton.onclick = async () => {
      const a = archivo.files[0];
      if (!a || ocupado) return;
      ocupado = boton.disabled = archivo.disabled = true;
      avance.hidden = false;
      avance.value = 0;
      di("Enviando…");
      const antes = (await mira() || info).segundos;
      const x = new XMLHttpRequest();
      x.open("POST", "/api/actualizar");
      x.setRequestHeader("X-Rory", "actualizar");
      x.setRequestHeader("Content-Type", "application/octet-stream");
      x.upload.onprogress = (e) => {
        avance.value = 100 * e.loaded / e.total;
        if (e.loaded === e.total) di("Comprobando e instalando. No desconectes el Echo…");
      };
      x.onload = () => {
        let r = {};
        try { r = JSON.parse(x.responseText); } catch { /* sin motivo legible */ }
        if (x.status === 200 && r.version) return espera(r.version, antes);
        di(r.error || "El Echo no aceptó el archivo.", "danger");
        libre();
      };
      x.onerror = () => {
        di("Se perdió la conexión con el Echo. Revisa la versión antes de repetir.", "danger");
        libre();
      };
      x.send(a);
    };
  }
  async function boot() {
    try {
      panelStatus = await api("/api/status", null, "GET");
      csrf = panelStatus.csrf || "";
      await render();
    } catch (e) {
      view.innerHTML = card("Error del panel", `<p class="danger">${escapeHtml(e.message)}</p><button id="otra">Reintentar</button>`);
      $("#otra").onclick = boot;
    }
  }
  $("#logout").onclick = async () => {
    if (ocupado) return;
    await api("/api/logout", {}).catch(() => {});
    csrf = "";
    active = "Inicio";
    render();
  };
  $("#menu").onclick = () => $("#side").classList.toggle("open");
  document.addEventListener("keydown", (e) => {
    if (e.key === "Escape") $("#side").classList.remove("open");
  });
  $("main").addEventListener("click", (e) => {
    if (!e.target.closest("#menu")) $("#side").classList.remove("open");
  });
  boot();
})();
