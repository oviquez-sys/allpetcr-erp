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
"""
from django.core.exceptions import ValidationError
from django.db import transaction

from catalogo.models import Producto

from .models import LineaCanasta

MAXIMO = 100000


def cantidades(empresa) -> dict:
    """{producto_id: cantidad} de lo que hay en la canasta."""
    return dict(LineaCanasta.objects.filter(producto__empresa=empresa).values_list("producto_id", "cantidad"))


def resumen(empresa) -> dict:
    c = cantidades(empresa)
    return {"productos": len(c), "unidades": sum(c.values())}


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
    return cantidad


def sacar(empresa, productos_ids=None) -> int:
    """Saca de la canasta esos productos (los de un proveedor que ya se
    pidió), o todo si no se dice cuáles. Devuelve cuántos sacó."""
    qs = LineaCanasta.objects.filter(producto__empresa=empresa)
    if productos_ids is not None:
        qs = qs.filter(producto_id__in=list(productos_ids))
    n, _ = qs.delete()
    return n
