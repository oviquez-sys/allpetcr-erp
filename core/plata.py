"""«La plata» en «¿Cómo vamos?» (16/12/2026).

Oscar preguntó si el tablero considera las compras. No: la ganancia se mide con
el costo de LO VENDIDO (lo correcto para saber si se gana), así que una semana
de surtir la tienda no se veía en ningún lado. Esta sección muestra lo que
falta para saber si la plata alcanza. Decisión de Oscar: por banco se ven
ENTRADAS y SALIDAS del periodo, no el saldo (core/bancos.py explica por qué).

Definiciones, todas del periodo elegido:

- **Cobrado en ventas**: ventas EMITIDAS repartidas por medio con
  `ventas.pagos.por_medio` (la única que sabe repartir un pago mixto). «Fiado»
  y «Producto devuelto» no son plata: se muestran aparte del total cobrado.
- **Entradas por banco**: tarjeta → Banco Nacional (el datáfono); SINPE → el
  banco anotado en la venta (vacío = Davivienda, el número de la tienda);
  abonos de fiado con tarjeta o SINPE por la misma regla (una transferencia
  de fiado no dice el banco: «Sin banco anotado»); efectivo depositado
  (retiros de caja) → el banco del depósito.
- **Salidas por banco**: compras de CONTADO recibidas en el periodo (total de
  la factura, con IVA) → su banco; pagos a proveedores vigentes → su banco.
  Lo viejo sin banco sale como «Sin banco anotado».
- **Compras del periodo**: recibidas (no anuladas), con IVA, de contado y a
  crédito.
- **Se les debe a proveedores**: el saldo de hoy (no del periodo). Solo es
  real si los pagos a proveedores se registran en Proveedores → Pagar.
- **Inventario**: valor al costo promedio al empezar y al terminar el
  periodo, sacado del kardex (stock y costo con que quedó cada producto en su
  último movimiento antes de esa hora).

Límites: no ve gastos que se pagan por fuera del ERP (alquiler, salarios,
servicios, comisiones del datáfono, retiros de los socios) ni transferencias
entre bancos. Por eso no es un saldo.
"""
from collections import OrderedDict
from datetime import datetime, time, timedelta
from decimal import Decimal

from django.db.models import F, OuterRef, Subquery, Sum
from django.utils import timezone

from . import bancos

CERO = Decimal("0")


def _inicio(dia):
    return timezone.make_aware(datetime.combine(dia, time.min))


def valor_inventario_al(empresa, momento) -> Decimal:
    """Valor del inventario (stock × costo promedio) justo antes de `momento`."""
    from catalogo.models import Producto
    from inventario.models import MovimientoInventario

    ultimo = (MovimientoInventario.objects.filter(producto=OuterRef("pk"), fecha__lt=momento)
              .order_by("-fecha", "-id"))
    filas = (Producto.objects.filter(empresa=empresa)
             .annotate(s=Subquery(ultimo.values("stock_resultante")[:1]),
                       c=Subquery(ultimo.values("costo_promedio_resultante")[:1]))
             .values_list("s", "c"))
    return sum(((s or CERO) * (c or CERO) for s, c in filas), CERO).quantize(Decimal("1"))


def calcular(empresa, desde, hasta) -> dict:
    from caja.models import RetiroCaja
    from compras.models import Compra, PagoProveedor, Proveedor
    from ventas.models import Abono, FacturaVenta, PagoVenta
    from ventas.pagos import por_medio

    ini, fin = _inicio(desde), _inicio(hasta + timedelta(days=1))
    M = FacturaVenta.MedioPago

    facturas = FacturaVenta.objects.filter(empresa=empresa, estado=FacturaVenta.Estado.EMITIDA,
                                           creado_en__gte=ini, creado_en__lt=fin)
    medios = {k: v["t"] for k, v in por_medio(facturas).items()}
    cobrado = sum((medios.get(m, CERO) for m in (M.EFECTIVO, M.TARJETA, M.SINPE)), CERO)

    entradas = OrderedDict((c, CERO) for c, _ in bancos.BANCOS)
    salidas = OrderedDict((c, CERO) for c, _ in bancos.BANCOS)

    def sumar(destino, banco, monto):
        clave = banco if banco in destino else ""
        destino[clave] = destino.get(clave, CERO) + (monto or CERO)

    sumar(entradas, bancos.BANCO_DATAFONO, medios.get(M.TARJETA, CERO))
    for banco, t in (facturas.filter(medio_pago=M.SINPE).order_by().values_list("banco_sinpe")
                     .annotate(t=Sum("total"))):
        sumar(entradas, banco or bancos.BANCO_SINPE, t)
    for banco, t in (PagoVenta.objects.filter(factura__in=facturas.filter(medio_pago=M.MIXTO), medio=M.SINPE)
                     .order_by().values_list("factura__banco_sinpe").annotate(t=Sum("monto"))):
        sumar(entradas, banco or bancos.BANCO_SINPE, t)
    abonos = Abono.objects.filter(documento__cliente__empresa=empresa, fecha__gte=ini, fecha__lt=fin)
    for medio, t in abonos.order_by().values_list("medio").annotate(t=Sum("monto")):
        if medio == Abono.Medio.TARJETA:
            sumar(entradas, bancos.BANCO_DATAFONO, t)
        elif medio == Abono.Medio.SINPE:
            sumar(entradas, bancos.BANCO_SINPE, t)
        elif medio == Abono.Medio.TRANSFERENCIA:
            sumar(entradas, "", t)          # no dice a qué banco
    for banco, t in (RetiroCaja.objects.filter(sesion__sucursal__empresa=empresa,
                                               estado=RetiroCaja.Estado.DEPOSITADO,
                                               depositado_en__gte=desde, depositado_en__lte=hasta)
                     .order_by().values_list("banco").annotate(t=Sum("monto"))):
        sumar(entradas, banco, t)

    compras = Compra.objects.filter(empresa=empresa, estado=Compra.Estado.RECIBIDA,
                                    recibida_en__gte=ini, recibida_en__lt=fin)
    con_iva = Sum(F("total") + F("iva"))
    compras_contado = compras.filter(forma_pago=Compra.Pago.CONTADO).aggregate(t=con_iva)["t"] or CERO
    compras_credito = compras.filter(forma_pago=Compra.Pago.CREDITO).aggregate(t=con_iva)["t"] or CERO
    for banco, t in (compras.filter(forma_pago=Compra.Pago.CONTADO).order_by()
                     .values_list("banco").annotate(t=con_iva)):
        sumar(salidas, banco, t)
    pagos = PagoProveedor.objects.filter(empresa=empresa, estado=PagoProveedor.Estado.VIGENTE,
                                         fecha__gte=desde, fecha__lte=hasta)
    pagado_proveedores = pagos.aggregate(t=Sum("monto"))["t"] or CERO
    for banco, t in pagos.order_by().values_list("banco").annotate(t=Sum("monto")):
        sumar(salidas, banco, t)

    por_banco = []
    for clave in list(entradas) + [k for k in salidas if k not in entradas]:
        e, s = entradas.get(clave, CERO), salidas.get(clave, CERO)
        if clave in bancos.NOMBRES or e or s:
            por_banco.append({"banco": bancos.nombre(clave), "entradas": e, "salidas": s, "neto": e - s})

    debe = list(Proveedor.objects.filter(empresa=empresa, saldo__gt=0).order_by("-saldo")
                .values("pk", "nombre", "saldo"))
    inv_ini = valor_inventario_al(empresa, ini)
    inv_fin = valor_inventario_al(empresa, min(fin, timezone.now()))
    pagado = compras_contado + pagado_proveedores
    return {
        "cobrado": cobrado,
        "efectivo": medios.get(M.EFECTIVO, CERO), "tarjeta": medios.get(M.TARJETA, CERO),
        "sinpe": medios.get(M.SINPE, CERO), "fiado": medios.get(M.CREDITO, CERO),
        "compras": compras_contado + compras_credito, "compras_contado": compras_contado,
        "compras_credito": compras_credito, "pagado_proveedores": pagado_proveedores,
        "pagado": pagado, "queda": cobrado - pagado,
        "por_banco": por_banco,
        "se_debe": sum((p["saldo"] for p in debe), CERO), "deudas": debe[:6],
        "inventario_inicio": inv_ini, "inventario_fin": inv_fin, "inventario_cambio": inv_fin - inv_ini,
    }
