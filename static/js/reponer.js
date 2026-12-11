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

  // Sinónimos y palabras mal escritas (11/12/2026): la misma búsqueda de la
  // caja (static/js/buscador.js) sobre el nombre, los códigos, la marca, el
  // proveedor y las `etiquetas` que manda el servidor. Primero la búsqueda
  // normal; solo si no encuentra nada, la que tolera errores.
  var parecido = document.getElementById('rpParecido');
  function pasaFiltro(fila) {
    if (filtro === 'decidir' && !fila.hasAttribute('data-decidir')) return false;
    if (filtro && filtro !== 'decidir' && fila.dataset.estado !== filtro) return false;
    return true;
  }
  function campos(fila) { return [fila.dataset.buscar || '', fila.dataset.etq || '']; }

  function aplicar() {
    var texto = buscar.value.trim();
    var palabras = sinTildes(texto).split(/\s+/).filter(Boolean);
    var activo = palabras.length > 0 || filtro !== '';
    var filas = Array.prototype.slice.call(document.querySelectorAll('.it'));
    var exacta = function (f) { return !texto || coincideTodasLasPalabras(texto, campos(f)); };
    var conErrores = function (f) { return coincideConErrores(texto, campos(f)); };
    var regla = exacta, usoErrores = false;
    if (texto && !filas.some(function (f) { return pasaFiltro(f) && exacta(f); })) { regla = conErrores; usoErrores = true; }
    var total = 0;
    filas.forEach(function (fila) {
      var ver = pasaFiltro(fila) && regla(fila);
      fila.hidden = !ver;
      if (ver) total++;
    });
    if (parecido) {
      parecido.hidden = !(usoErrores && total > 0);
      parecido.textContent = 'No encontré «' + texto + '» tal cual: te muestro lo más parecido.';
    }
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
