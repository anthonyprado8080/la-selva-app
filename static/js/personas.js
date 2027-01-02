/* Diálogo con la carta: agregar platos a una persona, cambiar uno o sumar a alguien nuevo. */
(function () {
  const dlg = document.getElementById('dlg-carta');
  if (!dlg) return;
  const enMesa = dlg.dataset.exigePlatos !== undefined, form = dlg.querySelector('form');
  const campo = (n) => form.elements[n], enviar = document.getElementById('carta-enviar'), buscar = document.getElementById('carta-buscar');
  const cantidades = [...form.querySelectorAll('.qty-val')], filas = [...form.querySelectorAll('.carta-fila')];
  const plano = (t) => t.normalize('NFD').replace(/[\u0300-\u036f]/g, '').toLowerCase();
  let modo = '';

  function actualizar() {
    const n = cantidades.reduce((s, i) => s + Selva.entero(i.value), 0);
    cantidades.forEach(Selva.ancho);
    filas.forEach((f) => f.classList.toggle('is-elegida', Selva.entero(f.querySelector('.qty-val').value) > 0 || f.querySelector('[type=radio]').checked));
    if (modo === 'cambiar') {
      enviar.textContent = 'Cambiar plato';
      enviar.disabled = !form.querySelector('[name=plato_id]:checked');
    } else {
      enviar.textContent = n ? 'Agregar ' + n + (n === 1 ? ' producto' : ' productos') : (modo === 'persona' ? 'Anotar sin platos por ahora' : 'Elige los platos');
      enviar.disabled = !n && (modo === 'agregar' || enMesa);
    }
  }
  function filtrar() {
    const q = plano(buscar.value.trim());
    filas.forEach((f) => { f.hidden = !plano(f.dataset.nombre).includes(q) || (modo === 'cambiar' && f.dataset.nombre === dlg.dataset.actual); });
    form.querySelectorAll('.carta-lista section').forEach((s) => { s.hidden = !s.querySelector('.carta-fila:not([hidden])'); });
    form.querySelector('.carta-nada').hidden = filas.some((f) => !f.hidden);
  }
  document.querySelectorAll('[data-carta]').forEach((b) => b.addEventListener('click', () => {
    form.reset();
    modo = b.dataset.carta;
    dlg.dataset.modo = modo; dlg.dataset.actual = b.dataset.plato || '';
    campo('accion').value = modo;
    campo('persona_id').value = modo === 'agregar' ? b.dataset.id : '';
    campo('linea_id').value = modo === 'cambiar' ? b.dataset.id : '';
    form.querySelectorAll('[data-solo]').forEach((c) => {
      c.hidden = c.dataset.solo !== modo;
      c.querySelector('input').disabled = c.hidden; c.querySelector('input').required = !c.hidden;
    });
    form.querySelectorAll('[name=plato_id]').forEach((r) => { r.disabled = modo !== 'cambiar'; });
    if (modo === 'cambiar') {
      campo('cantidad').max = campo('cantidad').value = b.dataset.cantidad;
      campo('cantidad').closest('.field').hidden = b.dataset.cantidad === '1';
      campo('nota').value = b.dataset.nota;
    }
    document.getElementById('carta-titulo').textContent = modo === 'persona' ? (b.dataset.titulo || 'Agregar persona')
      : modo === 'agregar' ? 'Platos para ' + b.dataset.persona : b.dataset.persona + ': cambiar ' + b.dataset.plato + ' por…';
    if (modo === 'persona' && b.dataset.persona) campo('nombre').value = b.dataset.persona;
    filtrar(); actualizar();
    dlg.showModal();
    form.querySelector('.carta-lista').scrollTop = 0;
    (modo === 'persona' && !b.dataset.persona ? campo('nombre') : buscar).focus();
  }));
  form.addEventListener('click', (e) => {
    const paso = e.target.closest('[data-paso]');
    if (paso) {
      const i = paso.parentElement.querySelector('.qty-val');
      i.value = Math.max(0, Selva.entero(i.value) + Number(paso.dataset.paso));
      actualizar();
    }
    const fila = e.target.closest('.carta-fila');
    if (fila && modo === 'cambiar') { fila.querySelector('[type=radio]').checked = true; actualizar(); }
  });
  form.addEventListener('change', actualizar);
  form.addEventListener('input', (e) => { if (e.target.matches('.qty-val')) actualizar(); });
  buscar.addEventListener('input', filtrar);
  form.addEventListener('keydown', (e) => { if (e.key === 'Enter' && e.target.matches('input')) e.preventDefault(); });
  form.addEventListener('submit', () => { enviar.disabled = true; });
})();
