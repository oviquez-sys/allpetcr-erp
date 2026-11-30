"""Qué se ve en la página web, y los medicamentos que no se publican (30/11/2026).

POR QUÉ EXISTE
--------------
Oscar: «se publicaron unos productos como los Guardian que son medicamentos
que no debieron publicarse… necesito que sea más fácil». La casilla
`Producto.publicar_web` (18/11) estaba escondida en la ficha de Ajustes de
inventario y en el admin: un producto a la vez y sin forma de ver de un
vistazo qué estaba en el sitio. Y los productos nuevos entraban publicados
aunque fueran medicamentos.

LO QUE HACE
-----------
- Pantalla `catalogo:web`: la lista con un interruptor por producto (se
  guarda al tocarlo), búsqueda, categoría, «se ven / no se ven» y casillas
  para ocultar o mostrar muchos de una vez.
- Arriba, «Revisá»: lo que PARECE medicamento y se ve en la web
  (`parece_medicamento`), con las casillas ya marcadas y un botón para
  ocultarlos todos. «Dejar en la web» lo saca de esa lista para siempre
  (`Producto.web_revisado`): la decisión es de Oscar, el sistema solo avisa.
- Un producto nuevo que es claramente medicamento (`es_medicamento`) entra
  SIN publicar, por donde sea que se cree (`Producto.save`).

CÓMO SE RECONOCE UN MEDICAMENTO
-------------------------------
`es_medicamento` (seguro): el nombre trae un antiparasitario o medicamento
conocido (Guardian, Frontline, NexGard, Bravecto…, «desparasitante»,
«antipulgas», «garrapatas», «antibiótico», «vacuna»), o el producto está en
«Salud y cuidado» y su descripción dice para qué es (pulgas, garrapatas,
desparasitar, ingrediente activo). Revisado contra lo publicado el 30/11/2026:
Guardian (fluralaner), Frontline, collares antipulgas, Uniplus y One
(desparasitantes), Neocan (antidiarreico), Neowell (antiinfeccioso). Quedan
para revisar, no se ocultan solos: el champú antipulgas Mr Dog (Higiene) y
los suplementos (Grizzly, Vitawell, Moka's, Growlac, Tabergat).

`parece_medicamento` (para revisar): lo anterior, más lo que tiene registro
veterinario («Registro MV», «uso veterinario»), forma de medicamento
(tabletas, suspensión, jarabe, crema, ungüento, inyectable) o es de «Dietas
veterinarias». Ahí caen también suplementos (aceite de salmón, vitaminas):
por eso solo se sugiere, no se oculta solo.
"""
import re

from django.db import transaction
from django.utils import timezone

NOMBRE_SEGURO = re.compile(
    r"guardian|nexgard|bravecto|simparica|credelio|frontline|revolution|advocate|drontal|milbemax|"
    r"fluralaner|afoxolaner|sarolaner|fipronil|selamectin|ivermect|praziquantel|"
    r"desparasit|antiparasit|antipulga|garrapat|medicament|antibi[oó]tic|vacuna",
    re.IGNORECASE,
)
DESCRIPCION_SALUD = re.compile(
    r"pulgas?\b|garrapat|desparasit|antiparasit|ingrediente activo|principio activo|"
    r"antidiarreic|antiinfeccios|antiinflamatori|antibi[oó]tic|antimic[oó]tic|antis[eé]ptic|analg[eé]sic",
    re.IGNORECASE,
)
PARA_REVISAR = re.compile(
    r"registro\s*mv|uso veterinario|m[eé]dico veterinario|\btabletas?\b|suspensi[oó]n|jarabe|"
    r"\bcrema\b|ung[uü]ento|pomada|inyectable|\bdosis\b",
    re.IGNORECASE,
)
RAIZ_SALUD = "Salud y cuidado"
CATEGORIAS_VETERINARIAS = {"Dietas veterinarias"}


def _raiz(producto):
    c = producto.categoria
    return c.padre if c is not None and c.padre_id else c


def es_medicamento(producto) -> str:
    """El motivo en palabras si es claramente medicamento; si no, ''."""
    m = NOMBRE_SEGURO.search(producto.nombre or "")
    if m:
        return f"el nombre dice «{m.group(0)}»"
    raiz = _raiz(producto) if producto.categoria_id else None
    if raiz is not None and raiz.nombre == RAIZ_SALUD:
        m = DESCRIPCION_SALUD.search(producto.descripcion or "")
        if m:
            return f"es de Salud y la descripción dice «{m.group(0)}»"
    return ""


def parece_medicamento(producto) -> str:
    """Motivo para pedirle a Oscar que lo revise, o ''."""
    motivo = es_medicamento(producto)
    if motivo:
        return motivo
    if producto.categoria_id and producto.categoria.nombre in CATEGORIAS_VETERINARIAS:
        return f"es de {producto.categoria.nombre}"
    texto = f"{producto.nombre or ''} {producto.descripcion or ''}"
    # Fuera de «Salud y cuidado»: un champú antipulgas en Higiene se sugiere,
    # pero no se oculta solo (también hay «peines para pulgas»).
    m = NOMBRE_SEGURO.search(texto) or DESCRIPCION_SALUD.search(texto) or PARA_REVISAR.search(texto)
    if m:
        return f"dice «{m.group(0)}»"
    return ""


def por_revisar(productos):
    """[(producto, motivo, seguro)] de los que se ven en la web, parecen
    medicamento y nadie dijo todavía «dejar en la web»."""
    salida = []
    for p in productos:
        if not p.publicar_web or p.web_revisado:
            continue
        motivo = parece_medicamento(p)
        if motivo:
            salida.append((p, motivo, bool(es_medicamento(p))))
    salida.sort(key=lambda x: (not x[2], x[0].nombre))
    return salida


@transaction.atomic
def cambiar(empresa, ids, publicar, usuario=None):
    """Muestra u oculta varios productos de una vez. Devuelve cuántos cambiaron.
    Decidirlo a mano cuenta como revisado: ya no se vuelve a sugerir."""
    from .models import Producto

    quien = getattr(usuario, "username", "") or "alguien"
    nota = f"{'Publicado' if publicar else 'Ocultado'} por {quien} el {timezone.localdate():%d/%m/%Y}"
    return (Producto.objects.filter(empresa=empresa, pk__in=list(ids))
            .exclude(publicar_web=publicar)
            .update(publicar_web=publicar, web_revisado=True, web_nota=nota[:150]))


def dejar_publicado(empresa, ids):
    """«Sí, que se vea»: deja de aparecer en la lista de revisar."""
    from .models import Producto

    return Producto.objects.filter(empresa=empresa, pk__in=list(ids)).update(web_revisado=True)
