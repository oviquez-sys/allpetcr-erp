"""Servicios de dominio de ventas.

registrar_venta es LA transacción central del sistema: factura + kardex +
caja se confirman juntos o no se confirma nada. El motor fiscal (Fase 2 §6)
decide el desglose de impuestos según el régimen de la empresa:

- RTS (hoy): el precio es el total; no se desglosa IVA en la venta.
- Tradicional (futuro): el precio incluye IVA según la tarifa del producto;
  se desglosa subtotal e impuesto, y aquí se activará el adaptador de
  facturación electrónica v4.4.
"""
from decimal import ROUND_DOWN, ROUND_HALF_UP, Decimal

from django.core.exceptions import ValidationError
from django.db import transaction
from django.utils import timezone

from caja.models import MovimientoCaja, SesionCaja
from caja.services import registrar_movimiento_caja
from catalogo.models import Producto
from core import bancos
from core.models import Empresa
from inventario.models import Bodega
from inventario.services import registrar_movimiento

from .models import Consecutivo, FacturaVenta, LineaVenta, PagoVenta

# Descuento máximo que un cajero puede aplicar por línea sin que un gerente
# autorice la venta (SEC-001, auditoría 2026-08-10). Antes no había ningún
# techo propio: el único freno era no vender bajo costo, que no protege el
# margen de productos con margen amplio (un cajero podía regalar la mitad
# del margen a un cómplice sin que nada lo bloqueara ni lo distinguiera de
# un descuento legítimo). Valor de negocio, no técnico — decidir con el
# dueño antes de cambiarlo.
DESCUENTO_MAXIMO_SIN_AUTORIZACION = Decimal("15")

# Valor máximo (precio de lista × cantidad) que un cajero puede regalar por
# línea sin que un gerente autorice la venta (SEC-006, auditoría 2026-08-10).
# Antes una regalía no tenía techo ni control de rol: cualquier cajero podía
# marcar es_regalia y sacar mercadería de cualquier valor sin cobrar nada, sin
# el piso de costo que sí protege a los descuentos (SEC-001). Valor de
# negocio, no técnico — decidir con el dueño antes de cambiarlo.
REGALIA_MAXIMA_SIN_AUTORIZACION = Decimal("5000")

# Redondeo del total (17/10/2026): para cobrar ₡13.500 en vez de ₡13.554
# cuando no hay vuelto. Es para eso, no para dar descuentos: un descuento de
# verdad se pone en la línea, con su tope y su rastro. Por eso tiene techo.
REDONDEO_MAXIMO_CAJERO = Decimal("500")
REDONDEO_MAXIMO_GERENTE = Decimal("1000")


def _desglose_fiscal(empresa, producto, total_linea):
    """Devuelve (subtotal, impuesto) de una línea según el régimen."""
    if empresa.regimen == Empresa.Regimen.SIMPLIFICADO:
        return total_linea, Decimal("0")
    # Sin tarifa asignada se usa la general (13 %), no 0: ver
    # catalogo.models.TARIFA_GENERAL_IVA. Antes un producto sin impuesto se
    # vendía en régimen tradicional sin IVA, sin avisar a nadie.
    tarifa = producto.tarifa_iva
    subtotal = (total_linea / (1 + tarifa / 100)).quantize(Decimal("0.01"))
    return subtotal, total_linea - subtotal


# Medios que pueden combinarse en un pago mixto (VEN-04). El crédito queda
# afuera a propósito: una venta a medias fiada necesitaría una CxC parcial,
# abonos contra una parte, y un reembolso que no sabe de qué parte salió. Si
# el cliente fía una parte, se hace como dos ventas.
MEDIOS_MIXTOS = ("EFE", "TAR", "SIN")


def _validar_pagos(pagos, total):
    """Normaliza la lista de pagos mixtos y exige que sume el total exacto."""
    limpios = []
    for p in pagos:
        medio = p.get("medio")
        monto = Decimal(str(p.get("monto") or 0)).quantize(Decimal("0.01"))
        if medio not in MEDIOS_MIXTOS:
            raise ValidationError("En un pago mixto solo se combinan efectivo, tarjeta y SINPE.")
        if monto < 0:
            raise ValidationError("Un monto del pago mixto no puede ser negativo.")
        if monto > 0:
            limpios.append({"medio": medio, "monto": monto})
    suma = sum((p["monto"] for p in limpios), Decimal("0"))
    if suma != total:
        raise ValidationError(
            f"Los pagos suman ₡{suma:,.2f} y la venta es de ₡{total:,.2f}: tienen que coincidir."
        )
    return limpios


def precio_linea(empresa, producto, cantidad, linea, *, promos, pct_cupon=Decimal("0"), cupon_obj=None,
                 permitir_bajo_costo=False, permitir_descuento_alto=False, permitir_regalia_alta=False):
    """Precio, descuento e IVA de UNA línea, con sus frenos (piso de costo,
    tope del cajero, regalía). Es el cálculo de `registrar_venta`, sacado a
    una función propia el 11/12/2026 para que la PROFORMA (ventas/proformas.py)
    cotice exactamente lo que la caja cobraría, sin copiar las reglas. No toca
    la base: devuelve un dict con lo calculado.
    `promos` = `catalogo.promociones.vigentes(...)` de los productos de la venta."""
    from catalogo.costos import costo_para_decidir
    from catalogo.promociones import oferta_de
    from manada.exclusiones import cupon_aplica

    motivo_regalia, promo_linea, gana_cupon, pct_cupon_l = "", None, False, Decimal("0")
    es_regalia = bool(linea.get("es_regalia", False))

    if es_regalia:
        # Regalía: se entrega gratis. No genera ingreso ni descuento; el
        # stock sale y su costo se registra como gasto de promoción.
        precio = Decimal("0")
        desc_l = Decimal("0")
        desc_pct = Decimal("0")
        total_linea = Decimal("0")
        sub_l = imp_l = Decimal("0")
        tipo_kardex = "REG"
        # Motivo obligatorio (SEC-006): sin esto, una regalía no deja
        # ningún rastro de por qué se entregó gratis (LineaVenta no está
        # auditada; el motivo es lo único que queda en el kardex).
        motivo_regalia = (linea.get("motivo") or "").strip()
        if not motivo_regalia:
            raise ValidationError(f"{producto.nombre}: toda regalía requiere un motivo.")
        # Techo de valor regalado sin autorización (SEC-006): a diferencia
        # del descuento, una regalía no tiene piso de costo propio — sin
        # este freno un cajero podía sacar mercadería de cualquier valor
        # sin cobrar nada y sin que nadie más lo autorizara.
        valor_regalado = (producto.precio_venta * cantidad).quantize(Decimal("0.01"))
        if not permitir_regalia_alta and valor_regalado > REGALIA_MAXIMA_SIN_AUTORIZACION:
            raise ValidationError(
                f"{producto.nombre}: una regalía de ₡{valor_regalado:.2f} supera el tope de "
                f"₡{REGALIA_MAXIMA_SIN_AUTORIZACION} que un cajero puede dar sin autorización. "
                "Pedile a un gerente que registre la venta."
            )
    else:
        precio = producto.precio_venta
        bruto_linea = (precio * cantidad).quantize(Decimal("0.01"))
        desc_pct = Decimal(str(linea.get("descuento_pct", 0) or 0))
        if desc_pct < 0 or desc_pct > 100:
            raise ValidationError(f"Porcentaje de descuento inválido para {producto.nombre} (0-100).")
        # Precio final por unidad (13/10/2026, pedido de Oscar): "lo vendo
        # en ₡2.000" en vez de adivinar qué % da ₡2.000. El porcentaje sale
        # de ahí con decimales (14,89 %) para que el total cierre EXACTO en
        # lo que se le dijo al cliente; el cajero nunca lo teclea. Pasa por
        # las mismas reglas de abajo: tope del cajero y piso de costo.
        precio_final = linea.get("precio_final")
        desc_l = None
        if precio_final not in (None, ""):
            precio_final = Decimal(str(precio_final)).quantize(Decimal("0.01"))
            if precio_final < 0 or precio_final > precio:
                raise ValidationError(
                    f"{producto.nombre}: el precio final debe estar entre ₡0 y su precio de ₡{precio:,.0f}."
                )
            desc_l = bruto_linea - (precio_final * cantidad).quantize(Decimal("0.01"))
            desc_pct = (desc_l * 100 / bruto_linea).quantize(Decimal("0.01")) if bruto_linea else Decimal("0")
        # El cupón de bienvenida no rebaja el alimento (05/11/2026,
        # manada/exclusiones.py): en esa línea es como si no hubiera cupón.
        pct_cupon_l = pct_cupon if (cupon_obj is None or cupon_aplica(cupon_obj, producto)) else Decimal("0")
        gana_cupon = pct_cupon_l > desc_pct
        if gana_cupon:
            # El cupón da más que lo negociado: gana el cupón (no se suman).
            desc_pct, desc_l = pct_cupon_l, None
        if desc_l is None:
            # A colón entero (13/10/2026): 13 % de ₡2.350 son ₡305,50 y el
            # total quedaba en ₡2.044,50 — nadie cobra ni da vuelto en
            # céntimos. Se redondea el descuento, no el precio.
            desc_l = (bruto_linea * desc_pct / 100).quantize(Decimal("1"), rounding=ROUND_HALF_UP)
        # Promoción (04/11/2026): si da más que lo negociado o el cupón,
        # gana la promoción (no se suman; empate = promoción, así la línea
        # queda atribuida a ella). Su descuento es exacto: precio de
        # oferta por cantidad, el mismo que muestran la web y el POS.
        promo_linea = None
        oferta = oferta_de(producto, promos[producto.pk]) if producto.pk in promos else None
        if oferta is not None:
            desc_promo = bruto_linea - (oferta["precio"] * cantidad).quantize(Decimal("0.01"))
            if desc_promo >= desc_l:
                desc_l, promo_linea, gana_cupon = desc_promo, oferta["item"], False
                desc_pct = (desc_l * 100 / bruto_linea).quantize(Decimal("0.01")) if bruto_linea else Decimal("0")
        total_linea = bruto_linea - desc_l
        sub_l, imp_l = _desglose_fiscal(empresa, producto, total_linea)
        # Bloqueo de venta bajo costo: lo que le queda al negocio por
        # unidad (ya con el descuento y SIN el IVA, que es de Hacienda)
        # no puede quedar por debajo del costo promedio. Antes se
        # comparaba el precio con IVA: en régimen tradicional dejaba pasar
        # ventas que perdían plata (20/09/2026).
        # Una promoción que un gerente marcó "vender bajo costo" ya está
        # autorizada; cualquier otra sigue frenada por el piso de costo.
        # Con un descuento de caja (o cupón) el piso es el costo de
        # reposición si es mayor (25/11/2026). Sin descuento, o con una
        # promoción que ya decidió el gerente, sigue el costo promedio:
        # el precio de lista y la promo no se frenan por esto.
        costo_piso = producto.costo_promedio
        if desc_l > 0 and promo_linea is None:
            costo_piso = costo_para_decidir(producto)
        if (not permitir_bajo_costo and costo_piso > 0
                and not (promo_linea is not None and promo_linea.permitir_bajo_costo)):
            precio_efectivo = sub_l / cantidad
            if precio_efectivo < costo_piso:
                por_cupon = " (por el cupón)" if pct_cupon_l and desc_pct == pct_cupon_l else ""
                raise ValidationError(
                    f"{producto.nombre}: el precio con descuento{por_cupon}, sin IVA (₡{precio_efectivo:.2f}), "
                    f"queda por debajo de lo que cuesta reponerlo (₡{costo_piso:.2f}). "
                    "Un gerente debe autorizar la venta bajo costo."
                )
        # Techo de descuento sin autorización (SEC-001): independiente del
        # piso de costo — un producto con margen amplio puede aceptar un
        # descuento grande sin bajar del costo, y aun así representar una
        # fuga de margen que un cajero no debería poder decidir solo.
        if (not permitir_descuento_alto and desc_pct > DESCUENTO_MAXIMO_SIN_AUTORIZACION
                and desc_pct > pct_cupon_l and promo_linea is None):
            raise ValidationError(
                f"{producto.nombre}: un descuento de {desc_pct}% supera el "
                f"{DESCUENTO_MAXIMO_SIN_AUTORIZACION}% que un cajero puede aplicar sin "
                "autorización. Pedile a un gerente que registre la venta."
            )
        tipo_kardex = "VEN"
    return {"es_regalia": es_regalia, "precio": precio, "desc_l": desc_l, "desc_pct": desc_pct,
            "total_linea": total_linea, "sub_l": sub_l, "imp_l": imp_l, "tipo_kardex": tipo_kardex,
            "motivo_regalia": motivo_regalia, "promo_linea": promo_linea, "gana_cupon": gana_cupon}

@transaction.atomic
def registrar_venta(*, sesion_caja, lineas, medio_pago, usuario, cliente=None,
                    permitir_bajo_costo=False, permitir_descuento_alto=False,
                    permitir_regalia_alta=False, pagos=None, clave_pos=None,
                    monto_recibido=None, cupon=None, redondeo=0, sin_cliente="",
                    pedido_web=None, envio_costo=None, credito_cambio=0, envio=None,
                    banco_sinpe="") -> FacturaVenta:
    """lineas: iterable de dicts {"producto_id": int, "cantidad": Decimal}.

    permitir_bajo_costo: por defecto NO se puede vender un producto por debajo
    de su costo promedio (protege el margen y cierra un hueco de fraude: un
    cajero descontando de más). El gerente sí puede autorizarlo (la vista lo
    pasa en True cuando quien vende es gerente).

    permitir_descuento_alto: por defecto un cajero no puede aplicar más de
    DESCUENTO_MAXIMO_SIN_AUTORIZACION por línea (SEC-001) — protege el margen
    en productos donde ese descuento no llega a bajar del costo, que es lo
    único que el freno anterior cubría. El gerente sí puede autorizarlo.

    permitir_regalia_alta: por defecto un cajero no puede marcar es_regalia
    en una línea cuyo valor de lista supere REGALIA_MAXIMA_SIN_AUTORIZACION
    (SEC-006). Toda regalía exige además un motivo (línea["motivo"]).

    pagos: solo con medio_pago="MIX", lista de {"medio", "monto"} que debe
    sumar el total (VEN-04).

    clave_pos: identificador único que el POS le pone a CADA venta. Si llega
    una que ya existe, se devuelve esa y no se crea otra (VEN-02: doble F1,
    reintento de la red).

    monto_recibido: efectivo que entregó el cliente; si viene, se guarda el
    vuelto (VEN-03).

    cupon: código de la manada (manada.Cupon), de un solo uso. Su porcentaje
    se aplica a cada línea que no sea regalía (si la línea ya traía un
    descuento mayor, queda el mayor: no se suman). El cupón se marca usado en
    ESTA transacción: si la venta falla, el cupón sigue disponible. El tope
    de descuento del cajero (SEC-001) no frena el porcentaje del cupón, que
    ya lo autorizó el negocio al definir la regalía; el piso de costo sí
    sigue mandando.

    redondeo: colones que se rebajan del total para dejarlo redondo (₡13.554
    → ₡13.500). Se reparte entre las líneas cobradas como descuento (así lo
    pide la factura electrónica) y queda anotado aparte en `redondeo`. Techo:
    REDONDEO_MAXIMO_CAJERO, o REDONDEO_MAXIMO_GERENTE si permitir_descuento_alto.

    pedido_web: número de un pedido web por confirmar (WEB-12) que se está
    cobrando en caja. La venta queda ligada a él en ESTA transacción: así se
    sabe que nació en el sitio aunque se pague en el mostrador. `envio_costo`
    es lo que la tienda le paga al mensajero por ese pedido (para medir).

    envio: {"monto", "pago"} del Uber que el cliente paga junto con la compra
    (26/11/2026). No es venta: queda en `factura.envio`, se cobra por el mismo
    medio y entra al cierre. Reglas en ventas/envios.py.

    credito_cambio: solo lo usa `ventas.cambios.registrar_cambio` (24/11/2026).
    Es el valor de lo que el cliente devolvió en ese momento: paga la venta
    hasta ese monto (medio CAM) y el resto se cobra por `medio_pago` /
    `pagos`. Si alcanza para todo, la venta queda pagada con CAM. La parte
    usada queda en `factura.credito_cambio_usado`."""
    if clave_pos:
        ya_hecha = FacturaVenta.objects.filter(clave_pos=clave_pos).first()
        if ya_hecha is not None:
            ya_hecha.repetida = True  # la vista no vuelve a imprimir
            return ya_hecha
    # Releer la sesión desde la BD con bloqueo: el objeto en memoria puede
    # estar desactualizado (p. ej., la caja se cerró desde otra pantalla).
    sesion_caja = SesionCaja.objects.select_for_update().get(pk=sesion_caja.pk)
    if sesion_caja.estado != SesionCaja.Estado.ABIERTA:
        raise ValidationError("No hay una sesión de caja abierta.")
    if not lineas:
        raise ValidationError("La venta no tiene líneas.")
    if medio_pago not in FacturaVenta.MedioPago.values:
        raise ValidationError("Medio de pago inválido.")
    if medio_pago == FacturaVenta.MedioPago.CREDITO and cliente is None:
        raise ValidationError("Una venta a crédito requiere seleccionar un cliente.")

    sucursal = sesion_caja.sucursal
    empresa = sucursal.empresa
    # Bodega principal explícita (auditoría 2026-07-28, BE-09) en vez de "la
    # primera que aparezca". Ver inventario.models.Bodega.principal_de.
    bodega = Bodega.principal_de(sucursal)
    if bodega is None:
        raise ValidationError("La sucursal no tiene bodega configurada.")

    cupon_obj = None
    pct_cupon = Decimal("0")
    if cupon:
        from manada.services import cupon_para_venta
        # Con bloqueo de fila: dos cajas cobrando con el mismo cupón a la vez
        # → la segunda espera, lo encuentra usado y su venta no se registra.
        cupon_obj = cupon_para_venta(empresa, cupon, bloquear=True)
        pct_cupon = cupon_obj.porcentaje
        if cliente is None:
            # La compra queda a nombre de quien trae el cupón: así la base de
            # la manada sabe qué compró cada uno.
            cliente = cupon_obj.cliente

    numero = Consecutivo.tomar(empresa, "FV")
    # Segunda mirada, ya con el consecutivo bloqueado: si dos envíos del mismo
    # cobro llegaron a la vez, el primero ya confirmó y este lo encuentra. Se
    # deshace lo de esta transacción, así el número tomado vuelve a quedar libre.
    if clave_pos:
        ya_hecha = FacturaVenta.objects.filter(clave_pos=clave_pos).first()
        if ya_hecha is not None:
            transaction.set_rollback(True)
            ya_hecha.repetida = True
            return ya_hecha
    factura = FacturaVenta.objects.create(
        empresa=empresa, sucursal=sucursal, sesion_caja=sesion_caja,
        numero=numero, cliente=cliente, medio_pago=medio_pago, usuario=usuario,
        clave_pos=clave_pos or None,
        # Banco al que llegó lo del SINPE (16/12/2026, core/bancos.py). Se
        # guarda tal cual; si la venta no trae SINPE, no se lee.
        banco_sinpe=bancos.valido(banco_sinpe),
        # Sin cliente siempre queda la razón (05/11/2026); sin razón = "no se
        # le preguntó", que es lo que el tablero tiene que poder contar.
        sin_cliente="" if cliente is not None else (
            sin_cliente if sin_cliente in FacturaVenta.SinCliente.values else FacturaVenta.SinCliente.SIN_PREGUNTAR),
    )

    # Orden estable de bloqueo: al recorrer las líneas se toma un lock de fila
    # sobre cada producto (en registrar_movimiento). Si dos cajas venden los
    # mismos productos en distinto orden, adquirir los locks siempre en el
    # mismo orden (por id de producto) evita interbloqueos (deadlock) en
    # PostgreSQL. El orden no afecta los totales (la suma es conmutativa).
    lineas = sorted(lineas, key=lambda l: l["producto_id"])
    # Promociones vigentes de los productos de esta venta (04/11/2026): la
    # caja las aplica sola, el cajero no tiene que acordarse de nada.
    # El precio de cada línea (promoción, cupón, descuento, piso de costo y
    # tope del cajero) lo calcula `precio_linea`, más arriba.
    from catalogo.promociones import vigentes as promos_vigentes
    promos = promos_vigentes(empresa, productos=[l["producto_id"] for l in lineas])

    subtotal = impuesto = total = descuento_total = Decimal("0")
    creadas = []
    cupon_aplicado = False
    for linea in lineas:
        producto = Producto.objects.get(pk=linea["producto_id"], activo=True)
        cantidad = Decimal(str(linea["cantidad"]))
        if cantidad <= 0:
            raise ValidationError(f"Cantidad inválida para {producto.nombre}.")
        r = precio_linea(empresa, producto, cantidad, linea, promos=promos, pct_cupon=pct_cupon,
                         cupon_obj=cupon_obj, permitir_bajo_costo=permitir_bajo_costo,
                         permitir_descuento_alto=permitir_descuento_alto,
                         permitir_regalia_alta=permitir_regalia_alta)
        es_regalia, precio, desc_l, desc_pct = r["es_regalia"], r["precio"], r["desc_l"], r["desc_pct"]
        total_linea, sub_l, imp_l, tipo_kardex = r["total_linea"], r["sub_l"], r["imp_l"], r["tipo_kardex"]
        motivo_regalia, promo_linea = r["motivo_regalia"], r["promo_linea"]
        cupon_aplicado = cupon_aplicado or r["gana_cupon"]

        # Kardex primero: si no hay stock, ValidationError revienta TODA la venta.
        registrar_movimiento(
            producto=producto, bodega=bodega, tipo=tipo_kardex,
            cantidad=-cantidad, referencia=numero, usuario=usuario,
            motivo=f"Regalía: {motivo_regalia}" if es_regalia else "",
        )
        creadas.append(LineaVenta.objects.create(
            factura=factura, producto=producto, cantidad=cantidad,
            precio_unitario=precio, descuento_pct=desc_pct if not es_regalia else 0,
            descuento_monto=desc_l if not es_regalia else 0, es_regalia=es_regalia,
            costo_unitario=producto.costo_promedio, total=total_linea,
            promocion=promo_linea.promocion if (not es_regalia and promo_linea is not None) else None,
            # Foto fiscal de la línea (VEN-08). En simplificado no hay tarifa
            # que declarar: se deja vacía en vez de inventar un 0 %.
            tarifa_iva=(producto.tarifa_iva if empresa.regimen == Empresa.Regimen.TRADICIONAL else None),
            subtotal=sub_l, impuesto=imp_l, cabys=producto.cabys or "",
        ))
        subtotal += sub_l; impuesto += imp_l; total += total_linea; descuento_total += desc_l

    redondeo = Decimal(str(redondeo or 0))
    if redondeo:
        _aplicar_redondeo(empresa, creadas, redondeo, total, permitir_bajo_costo,
                          REDONDEO_MAXIMO_GERENTE if permitir_descuento_alto else REDONDEO_MAXIMO_CAJERO)
        subtotal = sum((l.subtotal or 0 for l in creadas), Decimal("0"))
        impuesto = sum((l.impuesto or 0 for l in creadas), Decimal("0"))
        total = sum((l.total for l in creadas), Decimal("0"))
        descuento_total = sum((l.descuento_monto for l in creadas if not l.es_regalia), Decimal("0"))
        factura.redondeo = redondeo

    factura.subtotal, factura.impuesto, factura.total = subtotal, impuesto, total
    factura.descuento = descuento_total

    # Cuánto de este cobro es efectivo que entra al cajón.
    credito_cambio = Decimal(str(credito_cambio or 0)).quantize(Decimal("0.01"))
    usado_cambio = min(credito_cambio, total) if credito_cambio > 0 else Decimal("0")
    factura.credito_cambio_usado = usado_cambio
    if medio_pago == FacturaVenta.MedioPago.CAMBIO and usado_cambio < total:
        raise ValidationError(f"Falta cobrar la diferencia del cambio: ₡{total - usado_cambio:,.0f}.")
    from . import envios
    envio_monto, envio_pago = envios.leer(envio)
    envio_medio = ""
    if envio_monto:
        if usado_cambio > 0 or medio_pago in (FacturaVenta.MedioPago.CREDITO, FacturaVenta.MedioPago.CAMBIO):
            raise ValidationError("El envío no se puede fiar ni pagar con un cambio: cobralo en una venta aparte.")
        if medio_pago == FacturaVenta.MedioPago.MIXTO:
            pagos = [{"medio": str(p.get("medio")), "monto": Decimal(str(p.get("monto") or 0)).quantize(Decimal("0.01"))}
                     for p in (pagos or [])]
            suma = sum((p["monto"] for p in pagos), Decimal("0"))
            if suma != total + envio_monto:
                raise ValidationError(f"Los pagos suman ₡{suma:,.2f} y la venta con envío es de "
                                      f"₡{total + envio_monto:,.2f}: tienen que coincidir.")
            envio_medio, pagos = envios.repartir_mixto(pagos, envio_monto)
            if len(pagos) == 1:          # sin el envío, la venta quedó de un solo medio
                medio_pago, pagos = pagos[0]["medio"], None
                factura.medio_pago = medio_pago
        elif medio_pago in MEDIOS_MIXTOS:
            envio_medio = medio_pago
        else:
            raise ValidationError("Medio de pago inválido para el envío.")
        factura.envio, factura.envio_medio, factura.envio_pago = envio_monto, envio_medio, envio_pago
    if usado_cambio > 0:
        resto = total - usado_cambio
        if medio_pago == FacturaVenta.MedioPago.CREDITO:
            raise ValidationError("En un cambio, la diferencia no se puede fiar: cóbrela por otro medio.")
        if resto == 0:
            factura.medio_pago = FacturaVenta.MedioPago.CAMBIO
            efectivo = Decimal("0")
        else:
            if medio_pago == FacturaVenta.MedioPago.MIXTO:
                otros = _validar_pagos(pagos or [], resto)
            elif medio_pago in MEDIOS_MIXTOS:
                otros = [{"medio": medio_pago, "monto": resto}]
            else:
                raise ValidationError(f"Falta cobrar la diferencia del cambio: ₡{resto:,.0f}.")
            # Siempre mixta: una parte la pagó el producto devuelto (CAM) y
            # la otra entró de verdad (efectivo, tarjeta o SINPE).
            factura.medio_pago = FacturaVenta.MedioPago.MIXTO
            for p in [{"medio": FacturaVenta.MedioPago.CAMBIO, "monto": usado_cambio}] + otros:
                PagoVenta.objects.create(factura=factura, medio=p["medio"], monto=p["monto"])
            efectivo = sum((p["monto"] for p in otros if p["medio"] == "EFE"), Decimal("0"))
    elif medio_pago == FacturaVenta.MedioPago.CAMBIO:
        raise ValidationError("Medio de pago inválido.")
    elif medio_pago == FacturaVenta.MedioPago.MIXTO:
        pagos = _validar_pagos(pagos or [], total)
        if len(pagos) < 2:
            raise ValidationError("Un pago mixto necesita al menos dos medios con monto.")
        for p in pagos:
            PagoVenta.objects.create(factura=factura, medio=p["medio"], monto=p["monto"])
        efectivo = sum((p["monto"] for p in pagos if p["medio"] == "EFE"), Decimal("0"))
    elif medio_pago == FacturaVenta.MedioPago.EFECTIVO:
        efectivo = total
    else:
        efectivo = Decimal("0")

    campos = ["subtotal", "descuento", "impuesto", "total", "redondeo", "medio_pago",
              "envio", "envio_medio", "envio_pago"]
    # El vuelto se calcula sobre todo lo que se paga en efectivo, envío incluido.
    a_recibir = efectivo + (envio_monto if envio_medio == "EFE" else Decimal("0"))
    if monto_recibido not in (None, "") and a_recibir > 0:
        recibido = Decimal(str(monto_recibido)).quantize(Decimal("0.01"))
        if recibido < a_recibir:
            raise ValidationError(
                f"El cliente entregó ₡{recibido:,.0f} y en efectivo son ₡{a_recibir:,.0f}: falta plata."
            )
        factura.monto_recibido, factura.vuelto = recibido, recibido - a_recibir
        campos += ["monto_recibido", "vuelto"]
    factura.save(update_fields=campos)

    # El cupón solo se quema si rebajó algo. Si la promoción le ganó en todas
    # las líneas (04/11/2026) o la compra fue solo de alimento (05/11/2026),
    # el cliente no recibió nada por él: queda disponible para otra compra.
    if cupon_obj is not None and not cupon_aplicado:
        if not any(not l.get("es_regalia") for l in lineas):
            # Todo regalía: se rechaza en vez de dar a entender que se usó.
            raise ValidationError("El cupón no se puede usar en una venta sin productos cobrados.")
        cupon_obj = None
    if cupon_obj is not None:
        from manada.services import marcar_usado
        marcar_usado(cupon_obj, factura)

    # Una venta 100% regalía tiene total 0: no mueve caja (evita el
    # movimiento de monto cero, que además es inválido).
    if efectivo > 0:
        registrar_movimiento_caja(
            sesion=sesion_caja, tipo=MovimientoCaja.Tipo.VENTA, monto=efectivo,
            descripcion=f"Venta {numero}", referencia=numero, usuario=usuario,
        )
    if medio_pago == FacturaVenta.MedioPago.CREDITO:
        # Genera la cuenta por cobrar y valida el límite (revienta la venta
        # completa si el crédito no alcanza). No mueve caja: no hay efectivo.
        if total > 0:
            from .cxc import crear_cxc
            crear_cxc(factura=factura)

    # Asiento automático (venta + costo), en la misma transacción: si el
    # asiento no cuadra, la venta entera se revierte. Nadie digita contabilidad.
    from .contabilizar import asentar_venta
    asentar_venta(factura, usuario=usuario)
    envios.registrar(factura, sesion_caja, usuario)

    # Pedido web que se cobra en caja y campaña vigente (16/11/2026). Van al
    # final: con la venta ya completa, y sin poder tumbarla (ver los
    # docstrings de `concretar` y de `campanas.reglas.acreditar_venta`).
    es_web = False
    if pedido_web:
        from pedidos.por_confirmar import concretar
        es_web = concretar(pedido_web, factura, envio_costo=envio_costo) is not None
    # Un cambio no es una compra nueva: no da números del sorteo (24/11/2026).
    if not usado_cambio:
        from campanas.reglas import acreditar_venta
        acreditar_venta(factura, es_web=es_web, usuario=usuario)
    return factura


def _aplicar_redondeo(empresa, lineas, redondeo, total, permitir_bajo_costo, maximo):
    """Reparte el redondeo entre las líneas cobradas, en colones enteros y en
    proporción a lo que suma cada una (lo que sobra va a la más grande).
    Cada línea queda con su descuento y su desglose de IVA recalculados."""
    if redondeo != redondeo.to_integral_value() or redondeo < 0:
        raise ValidationError("El redondeo tiene que ser un monto entero de colones.")
    if redondeo > maximo:
        raise ValidationError(
            f"Un redondeo de ₡{redondeo:,.0f} es demasiado: el máximo es ₡{maximo:,.0f}. "
            "Si es un descuento, póngalo en el producto.".replace(",", ".")
        )
    cobradas = [l for l in lineas if not l.es_regalia and l.total > 0]
    if redondeo >= total or not cobradas:
        raise ValidationError("El redondeo no puede ser igual o mayor que el total de la venta.")
    base = sum((l.total for l in cobradas), Decimal("0"))
    partes = [(redondeo * l.total / base).quantize(Decimal("1"), rounding=ROUND_DOWN) for l in cobradas]
    mayor = max(range(len(cobradas)), key=lambda i: cobradas[i].total)
    partes[mayor] += redondeo - sum(partes)
    for linea, parte in zip(cobradas, partes):
        if not parte:
            continue
        linea.redondeo = parte
        linea.descuento_monto += parte
        linea.total -= parte
        linea.subtotal, linea.impuesto = _desglose_fiscal(empresa, linea.producto, linea.total)
        # El piso de costo manda también acá: redondear no puede servir para
        # vender bajo costo sin que un gerente lo autorice.
        from catalogo.costos import costo_para_decidir
        costo = costo_para_decidir(linea.producto)   # el redondeo es un descuento (25/11/2026)
        if not permitir_bajo_costo and costo > 0 and linea.subtotal / linea.cantidad < costo:
            raise ValidationError(
                f"{linea.producto.nombre}: con el redondeo queda por debajo del costo. "
                "Un gerente debe autorizar la venta."
            )
        linea.save(update_fields=["redondeo", "descuento_monto", "total", "subtotal", "impuesto"])


@transaction.atomic
def anular_factura(*, factura, motivo, usuario) -> FacturaVenta:
    """Anulación por movimientos inversos: el inventario regresa, el efectivo
    sale de caja. La factura original nunca se borra ni se edita."""
    factura = FacturaVenta.objects.select_for_update().get(pk=factura.pk)
    if factura.estado == FacturaVenta.Estado.ANULADA:
        raise ValidationError("La factura ya está anulada.")
    if not motivo or not motivo.strip():
        raise ValidationError("El motivo de anulación es obligatorio.")
    # Una venta con devoluciones ya NO se anula (auditoría 26/09/2026, VEN-01).
    # La anulación reversa las cantidades y el total ORIGINALES: sobre una
    # venta con una devolución parcial volvía a meter al inventario lo ya
    # devuelto y a sacar de caja otra vez lo ya reembolsado. Medido: venta de
    # ₡10.600, devolución de ₡5.300 y anulación = ₡15.900 fuera de caja y una
    # unidad fantasma. Lo que queda por devolver se devuelve con "Devolver".
    if factura.devoluciones.exists():
        raise ValidationError(
            "Esta venta ya tiene devoluciones, así que no se puede anular completa. "
            "Use «Devolver» para lo que falta devolver."
        )
    # Pagada (en parte) con un producto devuelto (24/11/2026): anularla
    # dejaría al cliente sin el producto nuevo y sin el devuelto. Lo que se
    # hace es devolver el producto nuevo.
    if factura.devoluciones_aplicadas.exists():
        raise ValidationError(
            "Esta venta salió de un cambio de producto, así que no se anula: use «Devolver» "
            "con el producto que se llevó."
        )

    # Se reversa contra la MISMA bodega de la que salió (BE-09).
    bodega = Bodega.principal_de(factura.sucursal)
    for linea in factura.lineas.all():
        registrar_movimiento(
            producto=linea.producto, bodega=bodega, tipo="DEV",
            cantidad=linea.cantidad, costo_unitario=Decimal("0"),
            referencia=f"ANU-{factura.numero}", motivo=motivo, usuario=usuario,
        )
    # Sale del cajón lo que entró en efectivo: todo en una venta de contado,
    # solo la parte en efectivo en un pago mixto.
    efectivo = sum((m for medio, m in factura.desglose_pagos() if medio == "EFE"), Decimal("0"))
    if efectivo > 0:
        from caja.services import sesion_abierta_de
        sesion = sesion_abierta_de(usuario)
        if sesion is None:
            raise ValidationError(
                "Para anular una venta en efectivo debe tener una caja abierta "
                "(el dinero devuelto sale de esa caja)."
            )
        registrar_movimiento_caja(
            sesion=sesion, tipo=MovimientoCaja.Tipo.ANULACION, monto=-efectivo,
            descripcion=f"Anulación {factura.numero}: {motivo}", referencia=factura.numero, usuario=usuario,
        )
    elif factura.medio_pago == FacturaVenta.MedioPago.CREDITO:
        # Cancela la CxC y libera el crédito (bloquea si ya tiene abonos).
        from .cxc import cancelar_cxc_por_anulacion
        cancelar_cxc_por_anulacion(factura=factura, usuario=usuario)
    if factura.envio > 0:
        from caja.services import sesion_abierta_de

        from .envios import anular as anular_envio
        anular_envio(factura, sesion_abierta_de(usuario), usuario)
    # El cupón de la manada vuelve a quedar disponible: una venta anulada no
    # fue la "primera compra" de nadie.
    from manada.services import liberar_por_anulacion
    liberar_por_anulacion(factura)

    factura.estado = FacturaVenta.Estado.ANULADA
    factura.motivo_anulacion = motivo.strip()
    factura.anulada_en = timezone.now()
    factura.anulada_por = usuario
    factura.save(update_fields=["estado", "motivo_anulacion", "anulada_en", "anulada_por"])
    # Una venta anulada no da números para el sorteo, y el pedido web que se
    # había cobrado con ella vuelve a quedar por confirmar.
    from campanas.reglas import recalcular_venta
    recalcular_venta(factura, motivo=f"Venta {factura.numero} anulada", usuario=usuario)
    from pedidos.por_confirmar import reabrir_por_anulacion
    reabrir_por_anulacion(factura)

    # Asiento inverso de la venta y del costo.
    from .contabilizar import asentar_anulacion
    asentar_anulacion(factura, usuario=usuario)
    return factura
