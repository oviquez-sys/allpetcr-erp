// Canasta del pedido en «Reponer» (11/12/2026, inventario/canasta.py).
//
// Sin JavaScript cada botón manda su formulario y la página vuelve a cargar.
// Con JavaScript se manda en segundo plano (cabecera X-Requested-With: fetch
// → JSON) para no perder el lugar en la lista mientras se va armando el
// pedido. Si algo falla, se manda el formulario normal.
(function () {
  'use strict';

  function pintarCuenta(n) {
    document.querySelectorAll('[data-cn-n]').forEach(function (el) {
      el.textContent = n;
      if (el.classList.contains('cn')) el.hidden = !n;
    });
  }

  function pintarFila(form, cantidad) {
    var en = cantidad > 0;
    var poner = form.querySelector('.cn-poner');
    var quitar = form.querySelector('.cn-quitar');
    var fila = form.closest('tr');
    form.classList.toggle('en', en);
    form.classList.remove('cambio');
    if (en) form.querySelector('input[name=cantidad]').value = cantidad;
    if (poner) poner.textContent = en ? '✓ En la canasta' : '🛒 Agregar';
    if (quitar) quitar.hidden = !en;
    if (fila) fila.classList.toggle('en-canasta', en);
  }

  document.addEventListener('input', function (e) {
    var form = e.target.closest && e.target.closest('form.cn');
    if (!form || !form.classList.contains('en')) return;
    form.classList.add('cambio');
    var poner = form.querySelector('.cn-poner');
    if (poner) poner.textContent = 'Guardar';
  });

  document.addEventListener('submit', function (e) {
    var form = e.target;
    if (form.classList.contains('cn-sacar')) {
      if (!window.confirm(form.dataset.pregunta || '¿Sacar de la canasta?')) e.preventDefault();
      return;   // este sí recarga: cambian los totales por proveedor
    }
    if (!form.classList.contains('cn')) return;
    var boton = e.submitter;
    var datos = new FormData(form);
    datos.set('accion', boton && boton.value ? boton.value : 'poner');
    e.preventDefault();
    if (boton) boton.disabled = true;
    fetch(form.action, {method: 'POST', body: datos, headers: {'X-Requested-With': 'fetch'}, credentials: 'same-origin'})
      .then(function (r) { return r.json().then(function (d) { return {r: r, d: d}; }); })
      .then(function (x) {
        if (boton) boton.disabled = false;
        if (!x.d.ok) { window.alert(x.d.error || 'No se pudo guardar.'); return; }
        pintarCuenta(x.d.productos);
        // En la pestaña «Canasta» cambian los totales y los grupos: se recarga.
        if (form.closest('table[data-recargar]')) { window.location.reload(); return; }
        pintarFila(form, x.d.cantidad || 0);
      })
      .catch(function () {
        if (boton) boton.disabled = false;
        var oculto = document.createElement('input');
        oculto.type = 'hidden'; oculto.name = 'accion'; oculto.value = datos.get('accion');
        form.appendChild(oculto);
        form.submit();     // sin conexión al JSON: el camino de siempre
      });
  });
})();
