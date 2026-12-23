/* Portada: cambia el plato que está sobre la mesa. Avanza solo hasta que la persona elige o pausa. */
(function () {
  'use strict';
  const portada = document.getElementById('portada');
  const fotos = Array.from(portada.querySelectorAll('.portada-foto img'));
  const botones = Array.from(portada.querySelectorAll('.plato-tab'));
  const pausa = document.getElementById('portada-pausa');
  if (botones.length < 2 || !pausa) return;
  const CADA = 5000;
  let actual = 0, reloj = null;

  function mostrar(i) {
    actual = i;
    fotos.forEach((f, n) => {
      f.classList.toggle('es-actual', n === i);
      if (n === i) f.removeAttribute('aria-hidden'); else f.setAttribute('aria-hidden', 'true');
    });
    botones.forEach((b, n) => b.setAttribute('aria-pressed', String(n === i)));
  }
  function girar(activo) {
    clearInterval(reloj);
    reloj = activo ? setInterval(() => { if (!document.hidden) mostrar((actual + 1) % fotos.length); }, CADA) : null;
    portada.classList.toggle('esta-girando', activo);
    pausa.querySelector('[data-pausa]').hidden = !activo;
    pausa.querySelector('[data-seguir]').hidden = activo;
    pausa.setAttribute('aria-label', activo ? 'Pausar el cambio de platos' : 'Seguir cambiando los platos');
  }
  botones.forEach((b, i) => b.addEventListener('click', () => { girar(false); mostrar(i); }));
  pausa.addEventListener('click', () => girar(!reloj));
  pausa.hidden = false;
  girar(!window.matchMedia('(prefers-reduced-motion: reduce)').matches);
})();
