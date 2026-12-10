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

Se pregunta ANTES que el cliente (11/12/2026). Oscar: «hay clientes que no
quieren dar datos y por ende no me da la opción». La pregunta pasó a ser una
oferta: «¿le avisamos por WhatsApp 3 días antes de que se le acabe?». Si dice
que sí, basta su WhatsApp (el nombre es opcional) y queda reconocido o creado
como cliente con permiso SOLO para ese aviso (`Cliente.acepta_avisos_alimento`,
aparte de «acepta promociones»: Ley 8968). `activar_avisos` es la única
puerta. Si dice que no, la caja sigue con «¿A nombre de quién?» como siempre.
"""
import re
from datetime import timedelta

from django.core.exceptions import ValidationError
from django.db import transaction


DIAS_RAPIDOS = (15, 21, 30, 45, 60)
# Nombre de quien solo dio su WhatsApp para el aviso. `historial.primer_nombre`
# lo reconoce y el mensaje sale sin nombre («Hola, ¿cómo está?»).
SIN_NOMBRE = "Cliente sin nombre"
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


def segun_compras(cliente, productos, hoy=None) -> dict:
    """{producto_id: días} que le dura ese saco SEGÚN LO QUE COMPRA
    (11/12/2026). Oscar: «el sistema también puede llevar un control de cada
    cuánto compra el cliente el alimento y automatizarlo».

    Desde la SEGUNDA compra ya se sabe: lo que se llevó antes (en kilos si
    todas las bolsas lo dicen, si no en bolsas) ÷ los días hasta HOY, que vuelve
    por más = cuánto come por día. El saco de hoy ÷ eso = cuántos días le dura.
    Misma fórmula = mismo alimento aunque cambie el tamaño (como `historial`).

    Es una PROPUESTA para la caja, no un dato: si compró en otro lado entre
    medio, sale de más, por eso el cajero lo confirma con el cliente.
    """
    from django.utils import timezone

    from .historial import _kilos, compras_de

    hoy = hoy or timezone.localdate()
    buscadas = {}
    for p in productos:
        buscadas.setdefault(_clave(p), []).append(p)
    antes = {}                                   # clave -> [(fecha, producto, cantidad)]
    for c in compras_de(cliente, desde=hoy - timedelta(days=365)):
        if c.fecha >= hoy:
            continue                             # lo de hoy es lo que se está vendiendo
        for producto, cantidad in c.lineas:
            k = _clave(producto)
            if k in buscadas:
                antes.setdefault(k, []).append((c.fecha, producto, cantidad))
    salida = {}
    for k, filas in antes.items():
        dias = (hoy - min(f for f, _, _ in filas)).days
        if dias <= 0:
            continue
        for nuevo in buscadas[k]:
            todos = [p for _, p, _ in filas] + [nuevo]
            en_kilos = all(_kilos(p) for p in todos)
            comido = sum(((_kilos(p) if en_kilos else 1) * q for _, p, q in filas), 0)
            if not comido:
                continue
            cuanto = _kilos(nuevo) if en_kilos else 1
            estimado = round(float(cuanto) * dias / float(comido))
            if 1 <= estimado <= DIAS_MAXIMO:
                salida[nuevo.pk] = estimado
    return salida


def activar_avisos(empresa, *, telefono, nombre="", cliente=None):
    """El cliente dijo «sí, avísenme» en la caja: queda con permiso para el
    aviso del alimento y con ese WhatsApp. Devuelve (cliente, nuevo).

    - Con `cliente` (ya elegido en la venta): si no tenía teléfono, se le
      pone este; si tenía otro, se cambia (lo está diciendo él en persona),
      salvo que ese número sea de OTRO cliente: ahí se frena, porque los
      avisos de uno le llegarían al otro.
    - Sin cliente: se busca por ese teléfono (últimos 8 dígitos). Si no hay
      nadie, se crea con el nombre que dio o, si no quiso, «Cliente sin
      nombre (8888-8888)».
    """
    from django.utils import timezone

    from ventas.models import Cliente

    from .identificar import avisar_si_mismo_nombre, por_telefono, solo_digitos

    digitos = solo_digitos(telefono)
    if len(digitos) < 8:
        raise ValidationError("Escriba el WhatsApp completo (8 dígitos).")
    if len(digitos) == 8:
        telefono = f"{digitos[:4]}-{digitos[4:]}"
    else:
        telefono = (telefono or "").strip()[:30]
    nombre = " ".join((nombre or "").split())[:150]

    with transaction.atomic():
        dueno = por_telefono(empresa, telefono)
        nuevo = False
        if cliente is not None:
            if dueno is not None and dueno.pk != cliente.pk:
                raise ValidationError(f"Ese WhatsApp ya es de otro cliente ({dueno.nombre}). Revise el número.")
            cliente = Cliente.objects.select_for_update().get(pk=cliente.pk, empresa=empresa)
            if solo_digitos(cliente.telefono)[-8:] != digitos[-8:]:
                cliente.telefono = telefono
        elif dueno is not None:
            cliente = Cliente.objects.select_for_update().get(pk=dueno.pk)
        else:
            cliente = Cliente.objects.create(
                empresa=empresa, telefono=telefono,
                nombre=nombre or f"{SIN_NOMBRE} ({telefono})",
            )
            nuevo = True
        if not nuevo and nombre and cliente.nombre.startswith(SIN_NOMBRE):
            cliente.nombre = nombre       # la vez pasada no lo dio; hoy sí
        cliente.acepta_avisos_alimento = True
        cliente.avisos_alimento_en = timezone.now()
        cliente.save()
    if nuevo and nombre:
        avisar_si_mismo_nombre(cliente, "Caja · aviso de alimento")
    return cliente, nuevo
