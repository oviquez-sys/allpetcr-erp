"""Factura proforma — reglas (11/12/2026).

Pedido de Oscar: en la caja, junto a Efectivo/Tarjeta/SINPE/Mixto, un botón
«Proforma» que haga «literalmente una factura proforma con el mismo formato de
la factura digital que ya existe».

- Es una COTIZACIÓN: no saca inventario, no toca caja ni contabilidad, no da
  números del sorteo y no usa cupones. La venta de la caja sigue tal cual (el
  carrito no se borra), por si el cliente paga ahí mismo.
- Precios: los de `ventas.services.precio_linea`, la misma función con que
  cobra la caja: precio de lista, promoción vigente, descuento en % o precio
  final, regalías, y los mismos frenos (piso de costo, tope del cajero). Lo
  que dice la proforma es lo que la caja cobraría hoy.
- Se cotiza aunque no haya existencia (una proforma suele ser para pedir
  aprobación de pago antes de comprar); por eso no pasa por el kardex.
- Vale `VALIDEZ_DIAS` días: después los precios pueden cambiar.
- Numeración propia «PRO-00000001» (`Consecutivo`, tipo PRO).
- Se ve con la plantilla de la factura (`ventas/factura.html`, `es_proforma`):
  mismo diseño, rotulada «Proforma» y con la leyenda de que no es factura.
"""
from datetime import timedelta
from decimal import Decimal

from django.core.exceptions import ValidationError
from django.db import transaction
from django.utils import timezone

from catalogo.models import Producto

from .models import Consecutivo, Proforma
from .services import precio_linea

VALIDEZ_DIAS = 8


@transaction.atomic
def crear(*, empresa, sucursal, lineas, usuario=None, cliente=None, nombre="", correo="", nota="",
          permitir_bajo_costo=False, permitir_descuento_alto=False, permitir_regalia_alta=False) -> Proforma:
    """`lineas`: lo mismo que manda el POS para cobrar ({producto_id, cantidad,
    descuento_pct, precio_final, es_regalia, motivo})."""
    from catalogo.promociones import vigentes

    lineas = [l for l in (lineas or []) if l.get("producto_id")]
    if not lineas:
        raise ValidationError("La proforma no tiene productos.")
    promos = vigentes(empresa, productos=[l["producto_id"] for l in lineas])
    detalle = []
    subtotal = impuesto = total = descuento = Decimal("0")
    for linea in lineas:
        producto = Producto.objects.filter(pk=linea["producto_id"], empresa=empresa, activo=True).first()
        if producto is None:
            raise ValidationError("Uno de los productos ya no está disponible.")
        cantidad = Decimal(str(linea.get("cantidad") or 0))
        if cantidad <= 0:
            raise ValidationError(f"Cantidad inválida para {producto.nombre}.")
        # En una proforma la regalía no saca nada del inventario: el motivo
        # se pide recién al cobrar. Acá basta con que diga «Regalo».
        datos = dict(linea)
        if datos.get("es_regalia") and not (datos.get("motivo") or "").strip():
            datos["motivo"] = "Proforma"
        r = precio_linea(empresa, producto, cantidad, datos, promos=promos,
                         permitir_bajo_costo=permitir_bajo_costo,
                         permitir_descuento_alto=permitir_descuento_alto,
                         permitir_regalia_alta=permitir_regalia_alta)
        detalle.append({
            "producto_id": producto.pk, "sku": producto.sku, "nombre": producto.nombre,
            "cantidad": str(cantidad), "precio": str(r["precio"]),
            "descuento_pct": str(r["desc_pct"] if not r["es_regalia"] else 0),
            "descuento": str(r["desc_l"] if not r["es_regalia"] else 0),
            "total": str(r["total_linea"]), "regalia": r["es_regalia"],
            "promocion": r["promo_linea"].promocion.nombre if r["promo_linea"] is not None else "",
        })
        subtotal += r["sub_l"]
        impuesto += r["imp_l"]
        total += r["total_linea"]
        if not r["es_regalia"]:
            descuento += r["desc_l"]
    nombre = " ".join((nombre or (cliente.nombre if cliente else "")).split())[:150]
    return Proforma.objects.create(
        empresa=empresa, sucursal=sucursal, numero=Consecutivo.tomar(empresa, "PRO"),
        cliente=cliente, nombre_cliente=nombre, correo=(correo or (cliente.email if cliente else "") or "")[:254],
        nota=(nota or "").strip()[:300], detalle=detalle,
        subtotal=subtotal, impuesto=impuesto, total=total, descuento=descuento,
        valida_hasta=timezone.localdate() + timedelta(days=VALIDEZ_DIAS), usuario=usuario,
    )
