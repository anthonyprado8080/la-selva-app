/* La Selva del Prado — comportamiento compartido por todas las páginas. */
(function () {
  'use strict';

  /* Cantidades: se suben de uno en uno o se escriben. Sin tope de pedido. */
  const entero = (texto) => parseInt(String(texto).replace(/\D/g, '').slice(0, 6), 10) || 0;
  const ancho = (input) => input.style.setProperty('--cifras', input.value.length || 1);
  window.Selva = { entero, ancho };
  const esCantidad = (e) => e.target instanceof HTMLInputElement && e.target.classList.contains('qty-val');
  document.addEventListener('focusin', (e) => { if (esCantidad(e)) requestAnimationFrame(() => e.target.select()); });
  document.addEventListener('input', (e) => {
    if (!esCantidad(e)) return;
    const limpio = e.target.value.replace(/\D/g, '');
    if (limpio !== e.target.value) e.target.value = limpio;
    ancho(e.target);
  }, true);
  document.addEventListener('change', (e) => { if (esCantidad(e)) e.target.value = entero(e.target.value); }, true);
  document.addEventListener('keydown', (e) => {
    if (e.key === 'Enter' && esCantidad(e)) { e.preventDefault(); e.target.blur(); }  // Enter confirma el número, no envía el pedido
  });

  /* Menú del encabezado en pantallas pequeñas */
  const toggle = document.querySelector('.nav-toggle');
  const nav = document.getElementById('site-nav');
  if (toggle && nav) {
    const abrirMenu = (abierto) => {
      nav.classList.toggle('is-open', abierto);
      toggle.setAttribute('aria-expanded', String(abierto));
      toggle.setAttribute('aria-label', abierto ? 'Cerrar menú' : 'Abrir menú');
    };
    toggle.addEventListener('click', () => abrirMenu(!nav.classList.contains('is-open')));
    document.addEventListener('click', (e) => {
      if (nav.classList.contains('is-open') && !e.target.closest('.site-header')) abrirMenu(false);
    });
    document.addEventListener('keydown', (e) => {
      if (e.key === 'Escape' && nav.classList.contains('is-open')) { abrirMenu(false); toggle.focus(); }
    });
  }

  /* Mostrar / ocultar contraseñas */
  document.querySelectorAll('[data-toggle-password]').forEach((btn) => {
    btn.addEventListener('click', () => {
      const input = document.getElementById(btn.dataset.togglePassword);
      if (!input) return;
      const mostrar = input.type === 'password';
      input.type = mostrar ? 'text' : 'password';
      btn.setAttribute('aria-pressed', String(mostrar));
      btn.setAttribute('aria-label', mostrar ? 'Ocultar clave' : 'Mostrar clave');
      const texto = btn.querySelector('[data-label]');
      if (texto) texto.textContent = mostrar ? 'Ocultar' : 'Ver';
    });
  });

  /* Avisos: se pueden cerrar; los de éxito se van solos */
  function cerrarAviso(aviso) {
    aviso.classList.add('is-leaving');
    setTimeout(() => aviso.remove(), 250);
  }
  document.querySelectorAll('.alert').forEach((aviso) => {
    const cerrar = aviso.querySelector('.alert-close');
    if (cerrar) cerrar.addEventListener('click', () => cerrarAviso(aviso));
    if (aviso.classList.contains('alert-ok')) setTimeout(() => cerrarAviso(aviso), 7000);
  });

  /* Diálogos: [data-open-dialog="id"] y [data-close-dialog] */
  document.addEventListener('click', (e) => {
    const abrir = e.target.closest('[data-open-dialog]');
    if (abrir) {
      const dlg = document.getElementById(abrir.dataset.openDialog);
      if (dlg && typeof dlg.showModal === 'function') dlg.showModal();
    }
    const cerrar = e.target.closest('[data-close-dialog]');
    if (cerrar) {
      const dlg = cerrar.closest('dialog');
      if (dlg) dlg.close();
    }
  });
  document.querySelectorAll('dialog.modal').forEach((dlg) => {
    dlg.addEventListener('click', (e) => { if (e.target === dlg) dlg.close(); });
  });

  /* Confirmación antes de acciones delicadas.
     Se declara en el botón o en el formulario: data-confirm="mensaje"
     y opcionalmente data-confirm-title y data-confirm-accept. */
  const dlgConfirm = document.getElementById('dlg-confirmar');
  document.addEventListener('submit', (e) => {
    const form = e.target;
    const origen = (e.submitter && e.submitter.dataset.confirm) ? e.submitter : (form.dataset.confirm ? form : null);
    if (!origen || form.dataset.confirmado === '1') {
      delete form.dataset.confirmado;
      return;
    }
    e.preventDefault();
    if (!dlgConfirm || typeof dlgConfirm.showModal !== 'function') {
      if (window.confirm(origen.dataset.confirm)) { form.dataset.confirmado = '1'; form.requestSubmit(e.submitter || undefined); }
      return;
    }
    dlgConfirm.querySelector('[data-confirm-title]').textContent = origen.dataset.confirmTitle || '¿Confirmar esta acción?';
    dlgConfirm.querySelector('[data-confirm-text]').textContent = origen.dataset.confirm;
    const aceptar = dlgConfirm.querySelector('[data-confirm-accept]');
    aceptar.textContent = origen.dataset.confirmAccept || 'Sí, continuar';
    const submitter = e.submitter;
    aceptar.onclick = () => {
      dlgConfirm.close();
      form.dataset.confirmado = '1';
      if (submitter) form.requestSubmit(submitter); else form.requestSubmit();
    };
    dlgConfirm.showModal();
  }, true);

  /* Fotos de platos: se achican antes de subir para que la carta cargue rápido en el celular */
  document.querySelectorAll('input[type="file"][name="imagen"]').forEach((campo) => {
    campo.addEventListener('change', async () => {
      const foto = campo.files[0];
      if (!foto || foto.size < 400 * 1024 || !window.createImageBitmap) return;
      try {
        const mapa = await createImageBitmap(foto);
        const escala = Math.min(1, 1200 / Math.max(mapa.width, mapa.height));
        const lienzo = document.createElement('canvas');
        lienzo.width = Math.round(mapa.width * escala); lienzo.height = Math.round(mapa.height * escala);
        const ctx = lienzo.getContext('2d');
        ctx.fillStyle = '#fff'; ctx.fillRect(0, 0, lienzo.width, lienzo.height);
        ctx.drawImage(mapa, 0, 0, lienzo.width, lienzo.height);
        const chica = await new Promise((ok) => lienzo.toBlob(ok, 'image/jpeg', 0.85));
        if (!chica || chica.size >= foto.size || campo.files[0] !== foto) return;
        const datos = new DataTransfer();
        datos.items.add(new File([chica], foto.name.replace(/\.[^.]+$/, '') + '.jpg', { type: 'image/jpeg' }));
        campo.files = datos.files;
      } catch (err) { /* se sube la foto original */ }
    });
  });

  /* Copiar un texto: data-copiar="…" */
  document.addEventListener('click', async (e) => {
    const b = e.target.closest('[data-copiar]');
    if (!b) return;
    const texto = b.querySelector('span'), antes = b.dataset.antes || texto.textContent;
    b.dataset.antes = antes;
    try { await navigator.clipboard.writeText(b.dataset.copiar); texto.textContent = 'Copiado'; }
    catch (err) { window.prompt('Copia este mensaje:', b.dataset.copiar); }
    setTimeout(() => { texto.textContent = antes; }, 2500);
  });

  /* Sincronización en vivo del salón (paneles de meseros y caja).
     Si cambia algo, la página se recarga sola salvo que el usuario esté escribiendo. */
  const vivo = document.querySelector('[data-live-url]');
  if (vivo) {
    const url = vivo.dataset.liveUrl;
    const banner = document.getElementById('sync-banner');
    const estado = vivo.querySelector('[data-live-text]');
    let firma = null;

    const sonar = () => {
      try {
        const ctx = new (window.AudioContext || window.webkitAudioContext)();
        const osc = ctx.createOscillator();
        const gain = ctx.createGain();
        osc.type = 'sine';
        osc.frequency.setValueAtTime(880, ctx.currentTime);
        osc.frequency.setValueAtTime(1174.66, ctx.currentTime + 0.12);
        gain.gain.setValueAtTime(0.08, ctx.currentTime);
        gain.gain.exponentialRampToValueAtTime(0.0001, ctx.currentTime + 0.35);
        osc.connect(gain); gain.connect(ctx.destination);
        osc.start(); osc.stop(ctx.currentTime + 0.36);
      } catch (err) { /* sin audio disponible */ }
    };

    const ocupado = () => {
      const activo = document.activeElement;
      const escribiendo = activo && ['INPUT', 'TEXTAREA', 'SELECT'].includes(activo.tagName);
      const dialogoAbierto = document.querySelector('dialog[open]');
      const renombrando = document.querySelector('details.rename[open]');
      return escribiendo || dialogoAbierto || renombrando;
    };

    const revisar = async () => {
      try {
        const resp = await fetch(url, { cache: 'no-store', headers: { 'Accept': 'application/json' } });
        if (!resp.ok) throw new Error(resp.status);
        const data = await resp.json();
        vivo.classList.remove('is-offline');
        if (estado) estado.textContent = 'En vivo';
        if (firma === null) { firma = data.firma; return; }
        if (data.firma !== firma) {
          firma = data.firma;
          if (vivo.dataset.liveSilencio === undefined) sonar();
          if (ocupado()) { if (banner) banner.classList.add('is-visible'); }
          else setTimeout(() => location.reload(), 450);
        }
      } catch (err) {
        vivo.classList.add('is-offline');
        if (estado) estado.textContent = 'Sin conexión';
      }
    };
    revisar();
    setInterval(revisar, Number(vivo.dataset.liveCada) || 8000);
  }

  /* Pestañas accesibles con recuerdo en la URL (#pestaña) */
  document.querySelectorAll('[data-tabs]').forEach((grupo) => {
    const tabs = Array.from(grupo.querySelectorAll('[role="tab"]'));
    const activar = (tab, enfocar) => {
      tabs.forEach((t) => {
        const sel = t === tab;
        t.setAttribute('aria-selected', String(sel));
        t.tabIndex = sel ? 0 : -1;
        const panel = document.getElementById(t.getAttribute('aria-controls'));
        if (panel) panel.hidden = !sel;
      });
      if (enfocar) tab.focus();
      history.replaceState(null, '', '#' + tab.dataset.hash);
    };
    tabs.forEach((tab, i) => {
      tab.addEventListener('click', () => activar(tab));
      tab.addEventListener('keydown', (e) => {
        if (e.key === 'ArrowRight') activar(tabs[(i + 1) % tabs.length], true);
        if (e.key === 'ArrowLeft') activar(tabs[(i - 1 + tabs.length) % tabs.length], true);
      });
    });
    const inicial = tabs.find((t) => '#' + t.dataset.hash === location.hash)
      || tabs.find((t) => t.dataset.default === 'true') || tabs[0];
    if (inicial) activar(inicial);
  });
})();
