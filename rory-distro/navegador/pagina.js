// Se inyecta en cada página de YouTube: calidad que el Echo puede con holgura, hueco para el video, teclado y botón de inicio.
(() => {
  const M = window.MediaSource;
  if (M) { // solo H.264 hasta 360p y 30 fotogramas: es lo único que decodifica roryh264
    const o = M.isTypeSupported.bind(M);
    M.isTypeSupported = t => {
      const w = Number(/width=(\d+)/i.exec(t)?.[1] || 0);
      const h = Number(/height=(\d+)/i.exec(t)?.[1] || 0);
      if (/vp0?[89]|av01|hev1|hvc1/i.test(t) || Math.max(w, h) > 640 ||
          Math.min(w, h) > 360 || Number(/framerate=(\d+)/i.exec(t)?.[1] || 0) > 31) return false;
      return o(t);
    };
  }
  addEventListener('dragstart', e => { e.preventDefault(); e.stopImmediatePropagation(); }, true); // con el dedo se desliza, no se arrastran imágenes
  if (window.top !== window) return;
  const di = m => { try { webkit.messageHandlers.rory.postMessage(m); } catch (e) {} };
  // Sin animaciones ni desenfoques costosos en CPU: YouTube deja girando indicadores invisibles y aplica blur/modo ambiente que ahogan el procesador.
  const css = `*,*::before,*::after{animation-duration:.001s!important;animation-delay:0s!important;animation-iteration-count:1!important;transition-duration:.001s!important;transition-delay:0s!important;backdrop-filter:none!important;-webkit-backdrop-filter:none!important;box-shadow:none!important;text-shadow:none!important}
    *{-webkit-user-drag:none!important}*:not(input):not(textarea){-webkit-user-select:none!important}::-webkit-scrollbar{display:none!important}.rory-mueve ytm-mobile-topbar-renderer,.rory-mueve ytm-pivot-bar-renderer,.rory-mueve #rory-inicio{display:none!important}video{object-fit:none!important;object-position:-9999px 0!important;background:#010203!important}
    ytm-cinematic-container-renderer,#cinematics,.ytp-cinematic-container{display:none!important}
    #rory-inicio{position:fixed;right:10px;top:4px;z-index:2147483646;height:40px;padding:0 16px;border-radius:20px;background:#272727;color:#fff;font:500 15px sans-serif;display:flex;align-items:center}
    #rory-tec{position:fixed;left:0;right:0;bottom:0;z-index:2147483647;background:#1f1f1f;padding:6px;display:none;user-select:none;-webkit-user-select:none}
    #rory-tec div{display:flex;justify-content:center}#rory-tec b{flex:1;max-width:92px;height:44px;margin:3px;border-radius:8px;background:#3d3d3d;color:#fff;font:500 20px sans-serif;display:flex;align-items:center;justify-content:center}
    #rory-tec b.a{flex:1.6;max-width:160px;background:#2b2b2b;font-size:15px}#rory-tec b.e{flex:5;max-width:460px}
    ytm-mobile-topbar-renderer header{padding-right:104px!important}ytm-open-app-button,a[href*="itunes.apple"],[aria-label="Abrir app"],.mobile-topbar-header-open-app-button,ytm-app-promo-renderer,.upsell-dialog-lightbox{display:none!important}`;
  let campo = null, tec = null, mayus = false, num = false;
  const LET = ['1234567890', 'qwertyuiop', 'asdfghjklñ', 'zxcvbnm'], SIG = ['1234567890', '@#$%&*()-+', 'áéíóúü¿?¡!', '.,:;/_\'"'];
  const pinta = () => {
    tec.textContent = '';
    (num ? SIG : LET).forEach((f, i) => { const d = document.createElement('div'), k = (t, c, v) => { const b = document.createElement('b'); b.textContent = t; b.className = c; b.dataset.k = v; d.append(b); };
      if (i === 3) k(num ? 'abc' : mayus ? 'ABC' : 'Mayús', 'a', num ? 'num' : 'may'); [...f].forEach(c => { const x = mayus ? c.toUpperCase() : c; k(x, '', x); }); if (i === 3) k('Borrar', 'a', 'del'); tec.append(d); });
    const d = document.createElement('div'); [[num ? 'abc' : '?!á', 'a', 'num'], ['espacio', 'e', ' '], ['Buscar', 'a', 'ir'], ['Cerrar', 'a', 'fin']].forEach(([t, c, v]) => { const b = document.createElement('b'); b.textContent = t; b.className = c; b.dataset.k = v; d.append(b); }); tec.append(d);
  };
  const tecla = k => {
    if (k === 'may') { mayus = !mayus; pinta(); } else if (k === 'num') { num = !num; pinta(); }
    else if (k === 'fin') { tec.style.display = 'none'; campo && campo.blur(); }
    else if (campo) {
      campo.focus();
      if (k === 'del') document.execCommand('delete');
      else if (k === 'ir') { const f = campo.form, q = campo.value; tec.style.display = 'none'; if (/search/.test(campo.name + campo.type + campo.className + campo.id) && q && location.hostname.endsWith('youtube.com')) location.href = '/results?search_query=' + encodeURIComponent(q); else if (f) f.requestSubmit(); campo.blur(); }
      else { document.execCommand('insertText', false, k); if (mayus) { mayus = false; pinta(); } }
    }
  };
  let antes = '', dicho = 0;
  const hueco = () => { // dónde va el video; el mayor que se vea
    const vs = document.querySelectorAll('video');
    const ya = Date.now();
    if (!vs.length && antes === '0 0 0 0' && ya - dicho <= 2000) return;
    let m = null, a = 0;
    for (const v of vs) { if (v.readyState < 2) continue; const r = v.getBoundingClientRect(), s = Math.min(r.right, innerWidth) - Math.max(r.left, 0), t = Math.min(r.bottom, innerHeight) - Math.max(r.top, 0); if (s > 8 && t > 8 && s * t > a) { a = s * t; m = r; } }
    const t = m ? [m.left, m.top, m.width, m.height].map(Math.round).join(' ') : '0 0 0 0'; if (t !== antes || ya - dicho > 2000) { antes = t; dicho = ya; di('sitio ' + t); } // se repite por si se perdió
  };
  let pedido = 0; const pideHueco = () => { if (!pedido) pedido = requestAnimationFrame(() => { pedido = 0; hueco(); }); };
  const listo = () => {
    const s = document.createElement('style'); s.textContent = css; document.documentElement.append(s);
    const i = document.createElement('div'); i.id = 'rory-inicio'; i.textContent = 'Inicio'; i.addEventListener('click', e => { e.stopPropagation(); di('cierra'); }); document.body.append(i);
    tec = document.createElement('div'); tec.id = 'rory-tec'; pinta(); document.body.append(tec);
    const para = e => { e.preventDefault(); e.stopPropagation(); }; ['mousedown', 'touchend', 'click'].forEach(n => tec.addEventListener(n, para, { passive: false }));
    let ult = 0; const baja = e => { para(e); if (e.timeStamp - ult < 60) return; ult = e.timeStamp; const b = e.target.closest('b'); if (b) tecla(b.dataset.k); };
    tec.addEventListener('touchstart', baja, { passive: false }); tec.addEventListener('mousedown', e => { if (!('ontouchstart' in window)) baja(e); });
    setInterval(hueco, 250);
    setInterval(() => { for (const b of document.querySelectorAll('ytm-mobile-topbar-renderer a,ytm-mobile-topbar-renderer button,ytm-mobile-topbar-renderer ytm-button-renderer')) if (/^\s*(abrir app|open app)\s*$/i.test(b.textContent)) b.style.display = 'none'; }, 1000);
    // El aviso «Obtén la mejor experiencia» (abrir la app, que aquí no existe) pausa el video: se cierra con su propia X y se sigue.
    setInterval(() => {
      const dlgs = document.querySelectorAll('tp-yt-paper-dialog,ytm-upsell-dialog-renderer,.dialog-container,[role="dialog"],.upsell-dialog-lightbox');
      if (!dlgs.length) return;
      for (const dlg of dlgs) {
        const b = [...dlg.querySelectorAll('button,a')].find(x => /(en la|open) app de youtube|(in the|open) youtube app/i.test(x.textContent) && x.getClientRects().length);
        if (!b) continue;
        const x = [...dlg.querySelectorAll('button,[role="button"]')].find(n => n !== b && /cerrar|close|descartar|dismiss|ahora no|not now|no, gracias/i.test((n.getAttribute('aria-label') || '') + ' ' + n.textContent) && n.getClientRects().length);
        if (x) { x.click(); setTimeout(() => window.roryMando(true), 400); return; }
      }
    }, 1000);
    // Permitir 144p en conexiones lentas y preferir 240p si está disponible.
    const calidad = () => {
      const p = document.getElementById('movie_player');
      if (!p?.setPlaybackQualityRange) return;
      try {
        const niveles = p.getAvailableQualityLevels?.() || [];
        p.setPlaybackQualityRange('tiny', niveles.includes('small') ? 'small' : 'medium');
      } catch (e) {}
    };
    document.addEventListener('loadstart', calidad, true);
    document.addEventListener('loadedmetadata', calidad, true);
    calidad();
  };
  addEventListener('focusin', e => { const t = e.target; if (t && (t.tagName === 'TEXTAREA' || (t.tagName === 'INPUT' && !/^(button|checkbox|radio|submit|range|file)$/.test(t.type)))) { campo = t; if (tec) { mayus = num = false; pinta(); tec.style.display = 'block'; } } }, true);
  document.body ? listo() : addEventListener('DOMContentLoaded', listo);
  // Deslizar con el dedo, con inercia: el motor no lo hace sin tarjeta gráfica. Lo que la página ya maneja (barra de avance, menús) no se toca.
  let q = null, inercia = 0, movio = 0, arrastro = false;
  addEventListener('click', e => { const si = arrastro && e.isTrusted; if (si) arrastro = false; if (si || performance.now() - movio < 400) { e.preventDefault(); e.stopImmediatePropagation(); } }, true); // soltar tras deslizar no es tocar
  const cajas = (n, x) => { const l = []; for (; n && n !== document.body && n !== document.documentElement; n = n.parentElement) { const c = getComputedStyle(n); if (x ? n.scrollWidth > n.clientWidth + 4 && /auto|scroll/.test(c.overflowX) : n.scrollHeight > n.clientHeight + 4 && /auto|scroll/.test(c.overflowY)) l.push(n); } return l; };
  addEventListener('touchstart', e => { cancelAnimationFrame(inercia); arrastro = false; const t = e.touches[0]; q = t && !(tec && tec.contains(e.target)) ? { x: t.clientX, y: t.clientY, ux: t.clientX, uy: t.clientY, t: e.timeStamp, tv: e.timeStamp, dv: 0, v: 0, eje: 0, n: e.target, c: null } : null; }, { passive: true, capture: true }); // antes que YouTube, que en algunas listas no deja pasar el aviso
  /* Mientras se desliza, los avisos del dedo se juntan en un solo movimiento por imagen y no llegan a YouTube, que si no los atiende dos veces: como dedo y como ratón simulado. */
  const mueve = (k, d) => { if (!d) return; k.eje === 1 ? k.c.scrollLeft += d : k.c.scrollTop += d; if (k.c === document.scrollingElement) barras(); };
  /* Las barras fijas obligan a repintar la pantalla entera a cada paso: se esconden al deslizar y vuelven al parar. */
  let vuelve = 0; const barras = () => { if (vuelve) clearTimeout(vuelve); else document.documentElement.classList.add('rory-mueve'); vuelve = setTimeout(() => { vuelve = 0; document.documentElement.classList.remove('rory-mueve'); }, 250); };
  let junta = 0, cuadro = 0;
  const desliza = (e, t) => {
    const x = q.eje === 1, d = x ? q.ux - t.clientX : q.uy - t.clientY, s = e.timeStamp - q.tv; q.ux = t.clientX; q.uy = t.clientY; q.t = e.timeStamp; movio = performance.now(); arrastro = true; junta += d;
    q.dv += d; if (s >= 8) { const p = Math.pow(.6, s / 10); q.v = p * q.v + (1 - p) * q.dv / s; q.dv = 0; q.tv = e.timeStamp; } // la velocidad no depende de cada cuánto avise el panel
    e.preventDefault(); e.stopImmediatePropagation();
    if (!cuadro) { const k = q; cuadro = requestAnimationFrame(() => { cuadro = 0; const d = junta; junta = 0; mueve(k, d); }); }
  };
  /* Aún no se sabe si es deslizar: YouTube lo ve antes y puede quedárselo (la barra de avance). Si solo corta el aviso, como en la lista junto al video, esa lista se mueve igual. */
  const decide = (k, e, t, llego) => {
    if (q !== k || k.eje) return; if (e.defaultPrevented) { q = null; return; }
    const a = Math.abs(t.clientX - k.x), b = Math.abs(t.clientY - k.y), eje = a > b ? 1 : 2, caja = cajas(k.n, eje === 1)[0]; if (!llego && !caja) return;
    k.c = caja || (eje === 2 ? document.scrollingElement : null); if (!k.c || (eje === 1 && k.n.closest('#movie_player'))) { q = null; return; }
    k.eje = eje; desliza(e, t);
  };
  const lejos = t => Math.abs(t.clientX - q.x) >= 8 || Math.abs(t.clientY - q.y) >= 8;
  addEventListener('touchmove', e => { const t = e.touches[0]; if (!q || !t) return; if (q.eje) desliza(e, t); else if (lejos(t)) { const k = q; setTimeout(() => decide(k, e, t, false)); } }, { passive: false, capture: true });
  addEventListener('touchmove', e => { const t = e.touches[0]; if (q && t && !q.eje && (e.defaultPrevented || lejos(t))) decide(q, e, t, true); }, { passive: false });
  for (const n of ['pointermove', 'mousemove']) addEventListener(n, e => { if (q && q.eje) e.stopImmediatePropagation(); }, true);
  // A YouTube le basta saber que la página se mueve cinco veces por segundo, y siempre al final.
  let scr = 0, ultimo = 0;
  addEventListener('scroll', e => { pideHueco(); if (!e.isTrusted) return; const y = performance.now(), t = e.target; clearTimeout(ultimo); if (y - scr > 200) { scr = y; return; } e.stopImmediatePropagation(); ultimo = setTimeout(() => { scr = performance.now(); t.dispatchEvent(new Event('scroll', { bubbles: t === document })); }, 200); }, { capture: true, passive: true });
  addEventListener('touchend', e => {
    const k = q; q = null; if (!k || !k.eje || e.timeStamp - k.t > 80) return; let v = k.v, u = performance.now();
    const paso = a => { const s = Math.min(50, a - u); u = a; const d = v * s; mueve(k, d); v *= Math.pow(.996, s); if (Math.abs(v) > .03) inercia = requestAnimationFrame(paso); }; inercia = requestAnimationFrame(paso);
  }, { passive: true, capture: true });
  addEventListener('touchcancel', () => { q = null; }, true);
  // Armidel o una alarma: se para y luego sigue, solo si sonaba. Un video que quiera empezar mientras tanto, espera.
  let pausado = false, quieto = false; const videos = () => [...document.querySelectorAll('video')];
  addEventListener('play', e => { if (quieto && e.target.tagName === 'VIDEO') { pausado = true; e.target.pause(); } }, true);
  window.roryCalla = si => {
    quieto = si; if (si) videos().forEach(v => { if (!v.paused) { pausado = true; v.pause(); } });
    else { if (pausado) { const v = videos().find(v => v.readyState >= 1) || videos()[0]; v && v.play().catch(() => {}); } pausado = false; }
  };
  window.roryMando = si => { if (si) { if (quieto) pausado = true; else { const v = videos()[0]; v && v.play().catch(() => {}); } } else { pausado = false; videos().forEach(v => v.pause()); } };
  // Medidas para saber cómo va en el Echo: lo que tarda en verse un video desde el toque y cuántas veces se para a esperar datos. Solo números.
  let toque = performance.now(), nuevo = true, esperas = 0;
  addEventListener('click', () => { toque = performance.now(); }, true);
  addEventListener('loadstart', e => { if (e.target.tagName === 'VIDEO') { nuevo = true; esperas = 0; } }, true);
  addEventListener('waiting', e => { if (e.target.tagName === 'VIDEO' && !nuevo && !e.target.seeking) esperas++; }, true);
  addEventListener('playing', e => { if (e.target.tagName === 'VIDEO' && nuevo) { nuevo = false; di('empieza ' + Math.round(performance.now() - toque)); } }, true);
  setInterval(() => { const v = videos().find(v => !v.paused && v.readyState > 2); if (v) di('sigue ' + esperas); }, 5000);
  if (/[?&]rory=1/.test(location.search)) { // lo pidió la voz: se abre el primer resultado
    const fin = Date.now() + 15000, t = setInterval(() => { const a = document.querySelector('ytm-video-with-context-renderer a[href*="/watch"],ytm-compact-video-renderer a[href*="/watch"]'); if (a) { clearInterval(t); a.click(); setTimeout(() => { const p = document.getElementById('movie_player'); if (p && p.unMute) p.unMute(); }, 4000); } else if (Date.now() > fin) clearInterval(t); }, 300);
  }
})();
