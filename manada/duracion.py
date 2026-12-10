"""¿Cuánto le dura el saco? — reglas (10/12/2026).

Pedido de Oscar: «en cada venta donde vaya un alimento (excluye latas y comida
húmeda; bolsas y sacos de perro y gato) una opción para registrar cuánto le
dura, para que en Manada se le recuerde unos 3 días antes de que se le acabe».

Decisiones de Oscar (10/12/2026):
- En la caja se PREGUNTA, con botones rápidos, y se puede SALTAR: si el
  cliente no sabe, la venta sigue.
- El recordatorio es una lista diaria («Avisar hoy») con el WhatsApp ya
  escrito: un toque y se envía desde el teléfono de la tienda. No hay envío
  automático (cuesta y pide trámite con Meta).
- La línea de la entrega a domicilio («compras de más de ₡20.000») queda
  fuera del mensaje hasta que se defina.

Qué es un saco (`es_saco`): raíz «Alimento» o ficha técnica «seco», y NO
húmedo: fuera la categoría «Alimento húmedo», las fichas «humedo» y los
nombres con lata, pouch, sobre o húmedo. Los de peces y tortugas cuelgan de
«Acuario»: no entran.

Cómo se usa el dato: `historial.consumibles` toma la duración declarada de la
ÚLTIMA compra de ese alimento por encima del ritmo calculado, porque la dijo
el dueño. Sin duración declarada, sigue el ritmo (dos compras o más).
"""
import re
from datetime import timedelta

from django.core.exceptions import ValidationError
from django.db import transaction


DIAS_RAPIDOS = (15, 21, 30, 45, 60)
DIAS_MAXIMO = 365
NO_ES_SACO = re.compile(r"\blatas?\b|pouch|\bsobres?\b|h[uú]med", re.IGNORECASE)


def es_saco(raiz: str | None, categoria: str | None, tipo_ficha: str | None, nombre: str | None) -> bool:
    if (tipo_ficha or "") == "humedo" or (categoria or "") == "Alimento húmedo":
        return False
    if NO_ES_SACO.search(nombre or ""):
        return False
    return (raiz or "") == "Alimento" or (tipo_ficha or "") == "seco"


def producto_es_saco(producto) -> bool:
    c = producto.categoria
    raiz = (c.padre.nombre if c.padre_id else c.nombre) if c is not None else ""
    ficha = producto.ficha_alimento if producto.ficha_alimento_id else None
    return es_saco(raiz, c.nombre if c is not None else "", ficha.tipo if ficha else None, producto.nombre)


def _clave(producto):
    """El mismo alimento aunque cambie el tamaño de la bolsa: la fórmula
    (misma regla que `historial.consumibles`)."""
    return ("F", producto.ficha_alimento_id) if producto.ficha_alimento_id else ("P", producto.pk)


def anteriores(cliente, productos) -> dict:
    """{producto_id: días} que dijo la última vez ESTE cliente para ese
    alimento (misma fórmula cuenta). Para proponerlo en la caja."""
    from .models import DuracionAlimento

    buscadas = {_clave(p): p.pk for p in productos}
    salida = {}
    for d in (DuracionAlimento.objects.filter(cliente=cliente).select_related("producto")
              .order_by("-fecha", "-id")[:60]):
        pid = buscadas.get(_clave(d.producto))
        if pid is not None and pid not in salida:
            salida[pid] = d.dias
    return salida


def registrar(*, factura, duraciones, usuario=None) -> int:
    """Guarda lo que se dijo en la caja para los sacos de ESTA venta.
    `duraciones` = {producto_id: días}. Ignora lo que no es saco o no está en
    la venta (no se confía en lo que manda el navegador). Devuelve cuántas."""
    from .models import DuracionAlimento

    if not duraciones or factura.cliente_id is None:
        return 0
    lineas = {l.producto_id: l.producto for l in factura.lineas.select_related(
        "producto__categoria__padre", "producto__ficha_alimento")}
    filas = []
    for pid, dias in dict(duraciones).items():
        try:
            pid, dias = int(pid), int(dias)
        except (TypeError, ValueError):
            continue
        producto = lineas.get(pid)
        if producto is None or not producto_es_saco(producto) or not (1 <= dias <= DIAS_MAXIMO):
            continue
        filas.append(DuracionAlimento(
            empresa=factura.empresa, cliente_id=factura.cliente_id, factura=factura, producto=producto,
            fecha=factura.creado_en.date(), dias=dias, creado_por=usuario,
        ))
    with transaction.atomic():
        DuracionAlimento.objects.bulk_create(filas, ignore_conflicts=True)
    return len(filas)


def declaradas(clientes_ids) -> dict:
    """{cliente_id: {(clave, fecha): días}} para `historial.consumibles`. Si
    el mismo día dijo dos cosas para el mismo alimento, gana la mayor (dos
    sacos juntos duran más que uno)."""
    from .models import DuracionAlimento

    salida = {}
    for d in (DuracionAlimento.objects.filter(cliente_id__in=list(clientes_ids))
              .select_related("producto")):
        por = salida.setdefault(d.cliente_id, {})
        k = (_clave(d.producto), d.fecha)
        por[k] = max(por.get(k, 0), d.dias)
    return salida


def corregir(*, duracion, dias) -> None:
    """Desde la ficha del cliente: «en realidad le dura 40 días»."""
    try:
        dias = int(dias)
    except (TypeError, ValueError):
        raise ValidationError("Escribí los días con un número.")
    if not (1 <= dias <= DIAS_MAXIMO):
        raise ValidationError(f"Entre 1 y {DIAS_MAXIMO} días.")
    duracion.dias = dias
    duracion.save(update_fields=["dias"])


def se_acaba(duracion):
    return duracion.fecha + timedelta(days=duracion.dias)
