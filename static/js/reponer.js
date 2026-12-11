// Reponer: buscador y filtros (11/12/2026, revisión de diseño).
//
// Todo pasa en el navegador sobre las filas que ya están en la página: escribir
// en el buscador o tocar «agotados» / «se acaban pronto» / «Sin decidir»
// esconde lo que no coincide, abre las secciones cerradas y pone en cada una
// cuántas quedan a la vista. Sin JavaScript se ve la lista completa.
(function () {
  'use strict';

  var buscar = document.getElementById('rpBuscar');
  if (!buscar) return;
  var limpiar = document.getElementById('rpLimpiar');
  var nada = document.getElementById('rpNada');
  var botones = document.querySelectorAll('[data-filtro]');
  var filtro = '';

  function sinTildes(t) {
    return (t || '').toLowerCase().normalize('NFD').replace(/[̀-ͯ]/g, '');
  }

  // Lo que había abierto antes de filtrar, para dejarlo igual al terminar.
  var secciones = Array.prototype.slice.call(document.querySelectorAll('details.sec'));
  secciones.forEach(function (d) { d.dataset.abierta = d.open ? '1' : ''; });

  function coincide(fila, palabras) {
    if (filtro === 'decidir' && !fila.hasAttribute('data-decidir')) return false;
    if (filtro && filtro !== 'decidir' && fila.dataset.estado !== filtro) return false;
    if (!palabras.length) return true;
    var texto = fila.dataset.texto || (fila.dataset.texto = sinTildes(fila.dataset.buscar));
    return palabras.every(function (p) { return texto.indexOf(p) !== -1; });
  }

  function aplicar() {
    var palabras = sinTildes(buscar.value).split(/\s+/).filter(Boolean);
    var activo = palabras.length > 0 || filtro !== '';
    var total = 0;
    document.querySelectorAll('.it').forEach(function (fila) {
      var ver = coincide(fila, palabras);
      fila.hidden = !ver;
      if (ver) total++;
    });
    secciones.forEach(function (d) {
      var visibles = d.querySelectorAll('.it:not([hidden])').length;
      d.hidden = activo && visibles === 0;
      d.open = activo ? visibles > 0 : d.dataset.abierta === '1';
      var n = d.querySelector('[data-sec-n]');
      if (n) n.textContent = activo ? visibles : d.querySelectorAll('.it').length;
    });
    botones.forEach(function (b) { b.classList.toggle('on', activo && b.dataset.filtro === filtro && filtro !== ''); });
    if (limpiar) limpiar.hidden = !activo;
    if (nada) nada.hidden = !activo || total > 0;
  }

  buscar.addEventListener('input', aplicar);
  botones.forEach(function (b) {
    b.addEventListener('click', function () {
      filtro = (filtro === b.dataset.filtro) ? '' : b.dataset.filtro;
      aplicar();
    });
  });
  if (limpiar) limpiar.addEventListener('click', function () { buscar.value = ''; filtro = ''; aplicar(); buscar.focus(); });
  // «/» lleva al buscador, como en tantas apps.
  document.addEventListener('keydown', function (e) {
    if (e.key === '/' && document.activeElement && !/INPUT|TEXTAREA|SELECT/.test(document.activeElement.tagName)) {
      e.preventDefault(); buscar.focus();
    }
  });
})();
