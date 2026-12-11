"""La canasta del pedido — reglas (11/12/2026).

Pedido de Oscar: «que esa pantalla de reponer sea similar a nuestra página
web, como un carrito de compras en el que decidimos qué agregamos a la canasta
(y sus cantidades) y qué no; poder ver qué llevamos en el carrito y después
generar el Excel con cada producto seleccionado y su proveedor, una pestaña
por proveedor».

- UNA canasta por empresa, compartida (Oscar y Francisco arman el mismo
  pedido desde computadoras distintas). Vive en la base, no en el navegador.
- Se agrega desde cualquier pestaña de Reponer. La cantidad propuesta es el
  «Pedir» calculado; se cambia antes o después de agregar.
- La pestaña «Canasta» de Reponer muestra lo elegido agrupado por proveedor, y
  su Excel trae una hoja por proveedor con «Pedir» = lo que pusieron.
- Nada se borra solo: cuando ya se le pidió a un proveedor, se saca su parte
  con «Ya se pidió» (o se vacía toda).

Decidir en la misma lista (11/12/2026, segunda parte). Oscar: «Para pedir»
junta lo vendido y lo agotado, y ahí mismo se decide:
- Agregar a la canasta un agotado que esperaba decisión = «Volver a pedir»
  (el aviso del Inicio deja de pedirla).
- «No volver a pedir» (`no_volver_a_pedir`): sale de «Para pedir» y de la
  canasta, y queda en su propia pestaña; `volver_a_pedir` lo regresa.
"""
from django.core.exceptions import ValidationError
from django.db import transaction
from django.utils import timezone

from catalogo.models import Producto

from .models import Agotamiento, LineaCanasta, NoVolverAPedir

MAXIMO = 100000


def cantidades(empresa) -> dict:
    """{producto_id: cantidad} de lo que hay en la canasta."""
    return dict(LineaCanasta.objects.filter(producto__empresa=empresa).values_list("producto_id", "cantidad"))


def resumen(empresa) -> dict:
    """Lo que dice la barra de la canasta (11/12/2026): cuántos productos,
    cuántas unidades y cuánto cuesta, con el mismo costo que la pestaña
    «Canasta» (reposición; si no hay, el promedio)."""
    from decimal import Decimal

    from catalogo.costos import reposiciones

    lineas = list(LineaCanasta.objects.filter(producto__empresa=empresa).select_related("producto"))
    costos = reposiciones([l.producto for l in lineas]) if lineas else {}
    total = Decimal("0")
    for l in lineas:
        costo = costos.get(l.producto_id) or l.producto.costo_promedio or Decimal("0")
        total += costo * l.cantidad
    return {"productos": len(lineas), "unidades": sum(l.cantidad for l in lineas),
            "total": int(total.quantize(Decimal("1")))}


def poner(empresa, producto_id, cantidad, usuario=None) -> int:
    """Deja ese producto con esa cantidad en la canasta (0 = lo saca).
    Devuelve la cantidad que quedó."""
    try:
        cantidad = int(str(cantidad).strip() or 0)
    except ValueError:
        raise ValidationError("La cantidad tiene que ser un número entero.")
    if cantidad < 0 or cantidad > MAXIMO:
        raise ValidationError("Esa cantidad no tiene sentido.")
    producto = Producto.objects.filter(pk=producto_id, empresa=empresa).first()
    if producto is None:
        raise ValidationError("No se encontró el producto.")
    with transaction.atomic():
        if cantidad == 0:
            LineaCanasta.objects.filter(producto=producto).delete()
        else:
            LineaCanasta.objects.update_or_create(
                producto=producto, defaults={"cantidad": cantidad, "agregado_por": usuario})
            # Ponerlo en la canasta ES decidir que se vuelve a pedir.
            NoVolverAPedir.objects.filter(producto=producto).delete()
            _decidir_aviso(producto, Agotamiento.Decision.PEDIR, usuario, solo_pendiente=True)
    return cantidad


def _decidir_aviso(producto, decision, usuario, nota=None, solo_pendiente=False):
    """Anota la decisión en el aviso de agotado abierto, si hay uno: es lo que
    apaga (o no) la alarma del Inicio."""
    qs = Agotamiento.objects.filter(producto=producto, repuesto_en__isnull=True)
    if solo_pendiente:
        qs = qs.filter(decision=Agotamiento.Decision.PENDIENTE)
    cambios = {"decision": decision, "decidido_por": usuario, "decidido_en": timezone.now()}
    if nota is not None:
        cambios["nota"] = nota[:200]
    qs.update(**cambios)


def no_volver_a_pedir(empresa, producto_id, usuario=None, nota=""):
    producto = Producto.objects.filter(pk=producto_id, empresa=empresa).first()
    if producto is None:
        raise ValidationError("No se encontró el producto.")
    nota = (nota or "").strip()[:200]
    with transaction.atomic():
        NoVolverAPedir.objects.update_or_create(producto=producto,
                                                defaults={"nota": nota, "decidido_por": usuario})
        LineaCanasta.objects.filter(producto=producto).delete()
        _decidir_aviso(producto, Agotamiento.Decision.NO_COMPRAR, usuario, nota=nota)
    return producto


def volver_a_pedir(empresa, producto_id, usuario=None):
    producto = Producto.objects.filter(pk=producto_id, empresa=empresa).first()
    if producto is None:
        raise ValidationError("No se encontró el producto.")
    with transaction.atomic():
        NoVolverAPedir.objects.filter(producto=producto).delete()
        _decidir_aviso(producto, Agotamiento.Decision.PEDIR, usuario, nota="")
    return producto


def descartados(empresa) -> dict:
    """{producto_id: NoVolverAPedir} de los que no se vuelven a pedir."""
    return {n.producto_id: n for n in NoVolverAPedir.objects.filter(producto__empresa=empresa)
            .select_related("decidido_por")}


def sacar(empresa, productos_ids=None) -> int:
    """Saca de la canasta esos productos (los de un proveedor que ya se
    pidió), o todo si no se dice cuáles. Devuelve cuántos sacó."""
    qs = LineaCanasta.objects.filter(producto__empresa=empresa)
    if productos_ids is not None:
        qs = qs.filter(producto_id__in=list(productos_ids))
    n, _ = qs.delete()
    return n
