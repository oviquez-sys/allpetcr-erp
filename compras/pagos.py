"""Pagos a proveedores (16/12/2026).

Al revisar «¿Cómo vamos?» con Oscar apareció un hueco: una compra a crédito
sube el saldo del proveedor (`Proveedor.saldo`, cuenta 2101), pero no había
forma de registrar el pago, así que «lo que se le debe» solo subía. Aquí vive
el pago, con el banco del que salió (core/bancos.py: lo elige quien paga).

Reglas:
- Se paga a cuenta del saldo del proveedor, no factura por factura: así lo
  manejan en la tienda (una transferencia puede cubrir varias facturas).
- No se puede pagar más de lo que se le debe: un pago de más casi siempre es
  un número mal escrito, o una compra que se registró de contado.
- Asiento: Cuentas por pagar (debe) contra Bancos (haber), en la fecha del
  pago (puede ser de días atrás: un pago que se hizo y no se anotó). Respeta
  el cierre de periodo, como todo asiento.
- No se borra: se ANULA con motivo y el asiento se revierte.
"""
from decimal import Decimal, InvalidOperation

from django.core.exceptions import ValidationError
from django.db import transaction
from django.utils import timezone

from contabilidad.services import cuenta, registrar_asiento
from core import bancos
from ventas.models import Consecutivo

from .models import PagoProveedor, Proveedor
from .services import _cuenta_cxp


def _monto(valor) -> Decimal:
    texto = str(valor or "").replace("₡", "").replace(" ", "").strip()
    # «150.000» y «150000» son lo mismo; «150.000,50» también se entiende.
    if "," in texto:
        texto = texto.replace(".", "").replace(",", ".")
    elif texto.count(".") >= 1 and len(texto.rsplit(".", 1)[-1]) == 3:
        texto = texto.replace(".", "")
    try:
        monto = Decimal(texto).quantize(Decimal("0.01"))
    except InvalidOperation:
        raise ValidationError(f"«{valor}» no es un monto válido.")
    if monto <= 0:
        raise ValidationError("El monto tiene que ser mayor que cero.")
    return monto


@transaction.atomic
def registrar_pago(*, empresa, proveedor, monto, banco, fecha=None, referencia="", nota="", usuario=None):
    monto = _monto(monto)
    banco = bancos.valido(banco)
    if not banco:
        raise ValidationError("Elegí de qué banco salió la plata.")
    fecha = fecha or timezone.localdate()
    if fecha > timezone.localdate():
        raise ValidationError("La fecha del pago no puede ser futura.")
    proveedor = Proveedor.objects.select_for_update().get(pk=proveedor.pk, empresa=empresa)
    if monto > proveedor.saldo:
        raise ValidationError(
            f"A {proveedor.nombre} se le deben ₡{proveedor.saldo:,.2f} según el ERP y el pago es de "
            f"₡{monto:,.2f}. Revisá el monto; si la diferencia es de una factura que no se registró, "
            "registrala primero en Recibir mercadería."
        )
    numero = Consecutivo.tomar(empresa, "PP")
    pago = PagoProveedor.objects.create(
        empresa=empresa, proveedor=proveedor, numero=numero, fecha=fecha, monto=monto, banco=banco,
        referencia=(referencia or "").strip()[:60], nota=(nota or "").strip()[:200], usuario=usuario,
    )
    registrar_asiento(
        empresa=empresa, fecha=fecha, origen="MAN", referencia=numero, usuario=usuario,
        descripcion=f"Pago {numero} a {proveedor.nombre} ({bancos.nombre(banco)})"[:200],
        lineas=[{"cuenta": _cuenta_cxp(empresa), "debe": monto},
                {"cuenta": cuenta(empresa, "bancos"), "haber": monto, "detalle": bancos.nombre(banco)}],
    )
    proveedor.saldo -= monto
    proveedor.save(update_fields=["saldo"])
    return pago


@transaction.atomic
def anular_pago(*, pago, motivo, usuario=None):
    motivo = (motivo or "").strip()
    if not motivo:
        raise ValidationError("Escribí por qué se anula el pago.")
    pago = PagoProveedor.objects.select_for_update().get(pk=pago.pk)
    if pago.estado == PagoProveedor.Estado.ANULADO:
        raise ValidationError("Ese pago ya estaba anulado.")
    registrar_asiento(
        empresa=pago.empresa, fecha=timezone.localdate(), origen="ANU", referencia=pago.numero, usuario=usuario,
        descripcion=f"Anulación del pago {pago.numero} a {pago.proveedor.nombre}"[:200],
        lineas=[{"cuenta": cuenta(pago.empresa, "bancos"), "debe": pago.monto, "detalle": bancos.nombre(pago.banco)},
                {"cuenta": _cuenta_cxp(pago.empresa), "haber": pago.monto}],
    )
    proveedor = Proveedor.objects.select_for_update().get(pk=pago.proveedor_id)
    proveedor.saldo += pago.monto
    proveedor.save(update_fields=["saldo"])
    pago.estado = PagoProveedor.Estado.ANULADO
    pago.anulado_por, pago.anulado_en, pago.motivo_anulacion = usuario, timezone.now(), motivo[:200]
    pago.save(update_fields=["estado", "anulado_por", "anulado_en", "motivo_anulacion"])
    return pago
