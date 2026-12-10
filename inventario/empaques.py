"""Abrir una caja para vender sus unidades sueltas (16/11/2026).

Pedido de Oscar: "que se pueda tomar un producto que traiga sobres
individuales, abrirlo y vender el mismo producto pero individual". Caso
típico: la caja de 12 sobres de alimento húmedo se vende entera, y cuando
alguien quiere un solo sobre se abre una.

Cómo se modela, y por qué:

- La caja y el sobre son DOS productos. Cada uno tiene su código de barras
  (el sobre trae el suyo de fábrica), su precio y su existencia. Si fuera un
  solo producto con "media caja" el POS, las etiquetas, el sitio y el kardex
  tendrían que entender fracciones de caja, y vender "0,083 cajas" no lo
  entiende nadie en el mostrador.
- La caja apunta a su unidad (`Producto.unidad_suelta`) y dice cuántas trae
  (`unidades_por_empaque`). Se configura una vez; después abrir es un clic.
- Abrir NO es un ajuste: es un movimiento propio (ABR) con UN documento
  (APE-…) que deja dos filas en el kardex: sale la caja y entran sus
  unidades. Así, al revisar la existencia del sobre, se ve de dónde salió.
- El costo viaja con la mercadería: cada unidad entra al costo promedio de la
  caja dividido entre las unidades. La plata en inventario no cambia (salvo
  céntimos de redondeo: ₡8.333,33 / 12 = ₡694,44 → ₡0,05 en la caja entera).
  Por eso NO hay asiento contable: caja y sobres están en la misma cuenta de
  Inventario, y un asiento de ₡0 entre la misma cuenta solo sería ruido.
- No se puede abrir lo que no hay (la regla de stock negativo de
  `registrar_movimiento` lo frena) y todo pasa en una transacción: o salen
  las cajas y entran los sobres, o no pasa nada.

Revisión del 09/12/2026 (Oscar: «siento que es un poco complejo o las veces
que lo he intentado no me ha servido»). Lo único que se había usado en
producción quedó AL REVÉS: el 07/12 se configuró «Pats individuales» (₡120)
como la caja y «Sabanillas para perros» (₡5.990, el paquete de 50) como la
unidad, y se «abrió» dos veces: 2 pads se volvieron 100 paquetes y el costo
promedio de las sabanillas bajó de ₡3.040 a ₡252. Por eso:
- `_validar_par` y `crear_unidad` frenan una unidad que vale más (precio o
  costo) que su caja: eso es siempre una caja y su unidad cruzadas.
- `deshacer_apertura` revierte una apertura con el MISMO costo con que entró
  (ver `registrar_movimiento(revertir_costo=)`), así el promedio vuelve.
- La pantalla configura y abre en un solo paso, y dice en palabras qué va a
  pasar («Abrir 1 paquete = entran 4 sobres»).
"""
from decimal import ROUND_HALF_UP, Decimal

from django.core.exceptions import ValidationError
from django.db import transaction
from django.utils import timezone

from catalogo.models import Producto

from .models import MovimientoInventario
from .services import registrar_movimiento

MAX_UNIDADES = 500  # una caja de más de 500 unidades es casi seguro un dedazo


PREFIJO_DESHACER = "DES-"


def _consecutivo():
    return f"APE-{timezone.now():%Y%m%d-%H%M%S}"


def _colones(valor) -> str:
    return f"₡{int(Decimal(valor or 0)):,}".replace(",", ".")


def costo_por_unidad(empaque: Producto) -> Decimal:
    """Costo promedio de la caja repartido entre sus unidades (2 decimales)."""
    n = empaque.unidades_por_empaque or 0
    if n <= 0:
        return Decimal("0")
    return (empaque.costo_promedio / n).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def sku_para_unidad(empaque: Producto) -> str:
    """<SKU de la caja>-U, o -U2, -U3… si ya existe. Cabe en 30 caracteres."""
    base = empaque.sku[:26]
    for i in range(1, 100):
        candidato = f"{base}-U" if i == 1 else f"{base}-U{i}"
        if not Producto.objects.filter(sku=candidato).exists():
            return candidato
    raise ValidationError("No se pudo armar un código para la unidad suelta.")


def _validar_unidades(unidades) -> int:
    try:
        unidades = int(unidades)
    except (TypeError, ValueError):
        raise ValidationError("Escribí cuántas unidades trae la caja.")
    if unidades < 2:
        raise ValidationError("Una caja que se abre trae al menos 2 unidades.")
    if unidades > MAX_UNIDADES:
        raise ValidationError(f"¿Seguro que trae {unidades}? El máximo es {MAX_UNIDADES}.")
    return unidades


def _validar_par(empaque: Producto, unidad: Producto):
    if unidad.pk == empaque.pk:
        raise ValidationError("La unidad suelta tiene que ser otro producto, no la misma caja.")
    if unidad.empresa_id != empaque.empresa_id:
        raise ValidationError("La unidad suelta es de otra empresa.")
    if unidad.unidad_suelta_id == empaque.pk:
        raise ValidationError(f"«{unidad.nombre}» ya se abre en «{empaque.nombre}»: quedaría en círculo.")
    # Una unidad nunca vale más que la caja que la trae (caso del 07/12/2026).
    al_reves = (
        (unidad.precio_venta and empaque.precio_venta and unidad.precio_venta > empaque.precio_venta)
        or (unidad.costo_promedio and empaque.costo_promedio and unidad.costo_promedio > empaque.costo_promedio)
    )
    if al_reves:
        raise ValidationError(
            f"Parece al revés: «{unidad.nombre}» ({_colones(unidad.precio_venta)}) vale más que "
            f"«{empaque.nombre}» ({_colones(empaque.precio_venta)}). Se abre el PAQUETE, el que trae varias "
            f"unidades adentro: entrá a «{unidad.nombre}» y ahí escaneá «{empaque.nombre}» como la unidad suelta.")


@transaction.atomic
def vincular_unidad(*, empaque: Producto, unidad: Producto, unidades) -> Producto:
    """La caja ya tiene su producto suelto en el catálogo: solo se enlazan."""
    unidades = _validar_unidades(unidades)
    _validar_par(empaque, unidad)
    empaque.unidad_suelta = unidad
    empaque.unidades_por_empaque = unidades
    empaque.save(update_fields=["unidad_suelta", "unidades_por_empaque", "actualizado_en"])
    return empaque


@transaction.atomic
def crear_unidad(*, empaque: Producto, unidades, nombre: str, precio_venta, codigo_barras: str = "",
                 presentacion: str = "") -> Producto:
    """Crea el producto suelto a partir de la caja y los enlaza.

    Hereda lo que es igual en la caja y en el sobre (categoría, marca,
    mascota, IVA, CABYS, foto, descripción y ficha de alimento: la fórmula es
    la misma). Lo que cambia se pide: nombre, precio y código de barras. El
    peso NO se calcula dividiendo el de la caja: "12 × 85 g" cargado como
    1 kg daría 83 g; mejor la presentación que diga el sobre."""
    unidades = _validar_unidades(unidades)
    nombre = (nombre or "").strip()
    if not nombre:
        raise ValidationError("Ponele nombre a la unidad suelta.")
    precio_venta = Decimal(str(precio_venta or 0))
    if precio_venta <= 0:
        raise ValidationError("Poné el precio de venta de la unidad suelta.")
    if empaque.precio_venta and precio_venta > empaque.precio_venta:
        raise ValidationError(
            f"Una unidad suelta no puede valer más que el paquete completo ({_colones(empaque.precio_venta)}). "
            "Revisá el precio, o si este producto es la unidad, entrá al paquete y abrilo desde ahí.")
    codigo_barras = (codigo_barras or "").strip()
    if codigo_barras:
        otro = Producto.objects.filter(codigo_barras=codigo_barras).first()
        if otro:
            raise ValidationError(f"El código {codigo_barras} ya es de «{otro.nombre}». "
                                  "Si ese es el sobre, elegilo en «Ya existe en el catálogo».")
    unidad = Producto.objects.create(
        empresa=empaque.empresa, sku=sku_para_unidad(empaque), nombre=nombre[:200],
        categoria=empaque.categoria, categoria_original=empaque.categoria_original,
        codigo_barras=codigo_barras, presentacion=(presentacion or "").strip()[:120],
        descripcion=empaque.descripcion, mascota=empaque.mascota, imagen=empaque.imagen,
        marca=empaque.marca, cabys=empaque.cabys, impuesto=empaque.impuesto,
        precio_venta=precio_venta, ficha_alimento=empaque.ficha_alimento,
        # El mínimo de estante de un sobre no es el de la caja: con 2 sobres
        # el aviso llega a tiempo para abrir otra caja.
        stock_minimo=Decimal("2"),
    )
    empaque.unidad_suelta = unidad
    empaque.unidades_por_empaque = unidades
    empaque.save(update_fields=["unidad_suelta", "unidades_por_empaque", "actualizado_en"])
    return unidad


@transaction.atomic
def abrir_empaque(*, empaque: Producto, cajas, bodega, usuario=None) -> dict:
    """Saca `cajas` del empaque y mete sus unidades sueltas, en un documento."""
    try:
        cajas = int(cajas)
    except (TypeError, ValueError):
        raise ValidationError("Escribí cuántas cajas vas a abrir (un número entero).")
    if cajas < 1:
        raise ValidationError("Escribí cuántas cajas vas a abrir.")
    # Se relee bloqueado: la configuración y el costo tienen que ser los de
    # este instante, no los que tenía la página cuando se abrió.
    empaque = Producto.objects.select_for_update().get(pk=empaque.pk)
    unidad = empaque.unidad_suelta
    n = empaque.unidades_por_empaque or 0
    if unidad is None or n < 2:
        raise ValidationError("Primero decí qué producto se vende suelto y cuántas unidades trae la caja.")
    costo = costo_por_unidad(empaque)
    referencia = _consecutivo()
    motivo = f"Se abrieron {cajas} × {empaque.nombre} ({n} unidades c/u)"[:200]
    salida = registrar_movimiento(
        producto=empaque, bodega=bodega, tipo=MovimientoInventario.Tipo.APERTURA,
        cantidad=Decimal(-cajas), referencia=referencia, motivo=motivo, usuario=usuario,
    )
    entrada = registrar_movimiento(
        producto=unidad, bodega=bodega, tipo=MovimientoInventario.Tipo.APERTURA,
        cantidad=Decimal(cajas * n), costo_unitario=costo, referencia=referencia,
        motivo=motivo, usuario=usuario,
    )
    return {"referencia": referencia, "salida": salida, "entrada": entrada,
            "unidades": cajas * n, "costo_unidad": costo}


@transaction.atomic
def deshacer_apertura(*, referencia: str, usuario=None) -> dict:
    """Revierte la apertura `referencia` (APE-…): salen las unidades que
    entraron, al MISMO costo con que entraron, y vuelven las cajas, al costo
    que tenían. Deja dos filas DES-APE-… en el kardex; la apertura no se
    borra. No se puede si ya se vendieron las unidades (no alcanzan) ni dos
    veces."""
    referencia = (referencia or "").strip()
    movs = list(MovimientoInventario.objects.select_related("producto")
                .filter(referencia=referencia, tipo=MovimientoInventario.Tipo.APERTURA))
    salida = next((m for m in movs if m.cantidad < 0), None)
    entrada = next((m for m in movs if m.cantidad > 0), None)
    if not referencia.startswith("APE-") or salida is None or entrada is None:
        raise ValidationError(f"No encontré la apertura «{referencia}».")
    deshacer = PREFIJO_DESHACER + referencia
    if MovimientoInventario.objects.filter(referencia=deshacer).exists():
        raise ValidationError(f"La apertura {referencia} ya se había deshecho.")
    motivo = f"Se deshizo la apertura {referencia}"
    sale = registrar_movimiento(
        producto=entrada.producto, bodega=entrada.bodega, tipo=MovimientoInventario.Tipo.APERTURA,
        cantidad=-entrada.cantidad, costo_unitario=entrada.costo_unitario, revertir_costo=True,
        referencia=deshacer, motivo=motivo, usuario=usuario,
    )
    vuelve = registrar_movimiento(
        producto=salida.producto, bodega=salida.bodega, tipo=MovimientoInventario.Tipo.APERTURA,
        cantidad=-salida.cantidad, costo_unitario=salida.costo_promedio_resultante,
        referencia=deshacer, motivo=motivo, usuario=usuario,
    )
    return {"referencia": deshacer, "sale": sale, "vuelve": vuelve}


def aperturas(empaque: Producto, limite: int = 8):
    """Las últimas aperturas de esta caja (la fila de salida de cada una),
    con `deshecha` puesto. Solo los APE-: la fila negativa de un DES- es de
    la unidad, no una apertura."""
    filas = list(MovimientoInventario.objects
                 .filter(producto=empaque, tipo=MovimientoInventario.Tipo.APERTURA, cantidad__lt=0,
                         referencia__startswith="APE-")
                 .select_related("usuario").order_by("-fecha", "-id")[:limite])
    hechas = set(MovimientoInventario.objects
                 .filter(referencia__in=[PREFIJO_DESHACER + f.referencia for f in filas])
                 .values_list("referencia", flat=True))
    for f in filas:
        f.deshecha = (PREFIJO_DESHACER + f.referencia) in hechas
    return filas


def nombre_para_unidad(empaque: Producto) -> str:
    """«Pink Snacks … Atún (paquete de 4)» → «Pink Snacks … Atún (1 unidad)».
    Solo una sugerencia: se puede cambiar antes de crear."""
    import re
    base = re.sub(r"\s*[\(\[]?\s*(paquete|caja|pack|bolsa|display)\s*(de|x)?\s*\d+[^\)\]]*[\)\]]?\s*$",
                  "", empaque.nombre, flags=re.IGNORECASE)
    base = re.sub(r"\s*\bx\s*\d+\s*$", "", base, flags=re.IGNORECASE).strip() or empaque.nombre
    return f"{base} (1 unidad)"


def guia_precio(empaque: Producto) -> dict:
    """Números para ayudar a poner el precio de la suelta (pantalla simple,
    09/12/2026). Costo = el de DECISIÓN del paquete (el mayor entre promedio y
    reposición, `catalogo.costos`): con un regalo del proveedor el promedio
    sale bajo y haría creer que se gana más. Margen mínimo = la política de
    precios (15 % alimento y snacks, 30 % lo demás; `compras.carga_masiva`).
    Todo como texto con punto decimal, porque va directo al JavaScript."""
    from catalogo.costos import costo_para_decidir
    from compras.carga_masiva import MARGEN_MINIMO_ALIMENTO, MARGEN_MINIMO_OTROS, RAICES_ALIMENTO

    c = empaque.categoria
    raiz = (c.padre if c is not None and c.padre_id else c)
    alimento = raiz is not None and raiz.nombre in RAICES_ALIMENTO
    costo = costo_para_decidir(empaque)
    return {
        "precio_caja": f"{Decimal(empaque.precio_venta or 0):f}",
        "costo_caja": f"{Decimal(costo or 0):f}",
        "tarifa": f"{Decimal(empaque.tarifa_iva):f}",
        "minimo": f"{(MARGEN_MINIMO_ALIMENTO if alimento else MARGEN_MINIMO_OTROS):f}",
    }
