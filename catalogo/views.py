"""Pantallas de catálogo: precios (cambiar el precio de venta y ver el
historial de precio y costo) y completar datos faltantes (mascota,
categoría, descripción — ver catalogo/completar.py). Solo gerente."""
import logging

from django.contrib import messages
from django.core import signing
from django.core.exceptions import ValidationError
from django.core.paginator import Paginator
from django.http import HttpResponse
from django.shortcuts import redirect, render
from django.views.decorators.http import require_POST

from core.roles import GERENTE, rol_requerido
from core.tenancy import documento_de_empresa, empresa_actual

from . import completar
from .consultas import pidio_agotados, productos_visibles
from .models import Categoria, Producto
from .services import cambiar_precio

logger = logging.getLogger(__name__)


@rol_requerido(GERENTE)
def precios(request):
    """Buscador de productos para revisar/ajustar precios."""
    q = (request.GET.get("q") or "").strip()
    agotados = pidio_agotados(request)
    # Filtro por empresa (auditoría 2026-07-28, ARQ-01): esta era una de las
    # tres consultas de producto que no lo aplicaban. Hoy da igual porque hay
    # una sola empresa; el día que haya dos, este listado mostraría precios
    # y costos de la otra.
    #
    # Filtro por existencias (regla del 02/08/2026, ver catalogo/consultas.py).
    # Con ?agotados=1 se ven también los que están en cero: revisar el precio
    # de algo antes de reponerlo es un caso real, y por eso acá la excepción
    # es un botón y no una prohibición.
    productos = productos_visibles(empresa_actual(request), incluir_agotados=agotados)
    if q:
        # Busca palabra por palabra, no la frase completa (28/09/2026, pedido
        # de Oscar: "balance 10kg" no encontraba "Balance Adulto Raza Pequeña
        # 10kg" porque esas dos palabras no aparecen juntas y en ese orden en
        # ningún campo). Cada palabra escrita tiene que aparecer en ALGUNO de
        # los campos —no todas en el mismo—, y las palabras entre sí se piden
        # todas (AND). Mismo criterio que ya usa el chat de ayuda
        # (core/chat_tools.py::buscar_producto).
        #
        # Cada palabra se busca en TODAS sus formas (`formas_de_palabra`):
        # "10kg" sin espacio también tiene que encontrar "10 kg" con espacio,
        # que es como queda el nombre al cargar una compra (presentación +
        # nombre + marca, ver catalogo/busqueda.py). Sin esto, escribir
        # "10kg" pegado —lo más natural al escribir rápido— no encontraba
        # ningún alimento, aunque el producto sí existiera.
        #
        # Desde el 20/10/2026 la búsqueda entiende sinónimos ("comida perro
        # cachorro" encuentra los "Puppy"): catalogo/palabras_clave.filtrar,
        # la misma regla del POS, Recibir mercadería, Etiquetas y el chat.
        from .palabras_clave import filtrar
        ids = [p.pk for p in filtrar(productos, q)]
        productos = productos.filter(pk__in=ids)
    # empresa e impuesto se traen juntos: el margen de cada fila los necesita
    # (precio sin IVA según régimen y tarifa) y si no, son 2 consultas por fila.
    productos = list(productos.select_related("empresa", "impuesto").order_by("nombre")[:60])
    # Margen con lo que cuesta reponer (25/11/2026, catalogo/costos.py), sin
    # una consulta por producto.
    from .costos import anotar
    anotar(productos)
    return render(request, "catalogo/precios.html", {
        "productos": productos, "q": q, "agotados": agotados,
    })


@rol_requerido(GERENTE)
def precio_producto(request, pk):
    """Detalle de un producto: cambiar el precio (POST) y ver ambos historiales."""
    producto = documento_de_empresa(Producto, request, pk=pk)

    if request.method == "POST":
        try:
            cambiar_precio(
                producto=producto,
                nuevo_precio=request.POST.get("nuevo_precio") or "0",
                usuario=request.user,
                motivo=request.POST.get("motivo") or "",
            )
            messages.success(request, "Precio actualizado. Quedó registrado en el historial.")
            return redirect("catalogo:precio_producto", pk=producto.pk)
        except ValidationError as e:
            messages.error(request, "; ".join(e.messages))
        except Exception as e:  # noqa: BLE001
            # Se sigue atrapando todo para no dejar al gerente frente a una
            # pantalla de error, pero ahora queda el rastro completo en el log
            # (auditoría 2026-07-28, BE-03). Un cambio de precio que falla sin
            # explicación es imposible de diagnosticar después.
            logger.exception("Fallo al cambiar el precio de %s", producto.sku)
            messages.error(request, f"No se pudo cambiar el precio: {e}")

    producto.refresh_from_db()
    cambios = producto.cambios_precio.select_related("usuario")[:50]
    # Histórico de costo: cada entrada del kardex guarda el costo resultante.
    movimientos_costo = (
        producto.kardex.select_related("usuario")
        .order_by("-fecha", "-id")[:50]
    )
    return render(request, "catalogo/precio_producto.html", {
        "producto": producto,
        "cambios": cambios,
        "movimientos_costo": movimientos_costo,
    })


# --------------------------------------------------------------------------
# Completar catálogo (20/09/2026) — ver catalogo/completar.py
# --------------------------------------------------------------------------

_SAL_FIRMA = "catalogo.completar"
_VIGENCIA_FIRMA = 60 * 60  # una hora para revisar la vista previa y confirmar
_POR_PAGINA = 40


def _filtros(request):
    falta = request.GET.get("falta") or ""
    return (falta if falta in completar.CAMPOS else ""), pidio_agotados(request)


@rol_requerido(GERENTE)
def completar_catalogo(request):
    """Lista de productos con datos incompletos, editable en la misma tabla."""
    empresa = empresa_actual(request)
    falta, agotados = _filtros(request)

    if request.method == "POST":
        categorias = {c.pk: c for c in Categoria.objects.select_related("padre")}
        ids = [int(x) for x in request.POST.getlist("producto") if x.isdigit()]
        cambios = []
        for p in Producto.objects.filter(empresa=empresa, pk__in=ids).select_related("categoria", "categoria__padre"):
            cat_id = request.POST.get(f"c_{p.pk}") or ""
            cambios += completar.proponer(
                p,
                mascota=completar.normalizar_mascota(request.POST.get(f"m_{p.pk}")) or "",
                categoria=categorias.get(int(cat_id)) if cat_id.isdigit() else None,
                descripcion=request.POST.get(f"d_{p.pk}") or "",
            )
        tocados = completar.aplicar(empresa, [c.a_dict() for c in cambios])
        if tocados:
            messages.success(request, f"Listo: se actualizaron {tocados} producto(s). Los que quedaron completos ya no aparecen en la lista.")
        else:
            messages.info(request, "No había cambios que guardar.")
        return redirect(request.get_full_path())

    pagina = Paginator(completar.pendientes(empresa, falta=falta, incluir_agotados=agotados), _POR_PAGINA).get_page(request.GET.get("pagina"))
    filas = []
    for p in pagina:
        f = completar.faltantes(p)
        filas.append({"p": p, "falta": f, "etiquetas": [completar.ETIQUETA_CAMPO[x].lower() for x in f]})
    return render(request, "catalogo/completar.html", {
        "pagina": pagina,
        "filas": filas,
        "falta": falta,
        "agotados": agotados,
        "conteos": completar.conteos(empresa, incluir_agotados=agotados),
        "mascotas": completar.MASCOTAS,
        "categorias": completar.opciones_categoria(),
        "etiqueta_campo": completar.ETIQUETA_CAMPO,
    })


@rol_requerido(GERENTE)
def completar_excel(request):
    """Descarga los pendientes (con el mismo filtro de la pantalla)."""
    empresa = empresa_actual(request)
    falta, agotados = _filtros(request)
    contenido = completar.exportar_excel(completar.pendientes(empresa, falta=falta, incluir_agotados=agotados))
    respuesta = HttpResponse(contenido, content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
    respuesta["Content-Disposition"] = 'attachment; filename="catalogo_por_completar.xlsx"'
    return respuesta


@rol_requerido(GERENTE)
@require_POST
def completar_subir(request):
    """Paso 1 de 2: lee el Excel y muestra qué cambiaría. No guarda nada."""
    archivo = request.FILES.get("archivo")
    if archivo is None:
        messages.error(request, "Elegí el archivo de Excel antes de subirlo.")
        return redirect("catalogo:completar")
    revision = completar.revisar_excel(empresa_actual(request), archivo)
    # Desde el 12/12/2026 viajan también las categorías a crear o renombrar
    # (hoja «Categorías nuevas»): se aplican primero, en la misma confirmación.
    firma = signing.dumps({"cambios": [c.a_dict() for c in revision.cambios],
                           "acciones": [a for a in revision.acciones if a["estado"] in ("crear", "renombrar")]},
                          salt=_SAL_FIRMA, compress=True)
    return render(request, "catalogo/completar_revision.html", {
        "revision": revision,
        "firma": firma,
        "productos_afectados": len({c.sku for c in revision.cambios}),
        "cambia_categoria": revision.cuantos("categoria"),
        "cambia_mascota": revision.cuantos("mascota"),
        "etiqueta_campo": completar.ETIQUETA_CAMPO,
    })


@rol_requerido(GERENTE)
@require_POST
def completar_confirmar(request):
    """Paso 2 de 2: aplica exactamente lo que se mostró en la vista previa."""
    try:
        cambios = signing.loads(request.POST.get("firma") or "", salt=_SAL_FIRMA, max_age=_VIGENCIA_FIRMA)
    except signing.SignatureExpired:
        messages.error(request, "La vista previa venció (más de una hora). Subí el Excel de nuevo.")
        return redirect("catalogo:completar")
    except signing.BadSignature:
        messages.error(request, "No se pudo leer la vista previa. Subí el Excel de nuevo.")
        return redirect("catalogo:completar")
    acciones = []
    if isinstance(cambios, dict):          # firma desde el 12/12/2026
        cambios, acciones = cambios.get("cambios") or [], cambios.get("acciones") or []
    from django.db import transaction
    with transaction.atomic():
        hecho = completar.aplicar_categorias(acciones)
        tocados = completar.aplicar(empresa_actual(request), cambios)
    extra = []
    if hecho["creadas"]:
        extra.append(f"{hecho['creadas']} categoría(s) nueva(s)")
    if hecho["renombradas"]:
        extra.append(f"{hecho['renombradas']} con nombre nuevo")
    messages.success(request, f"Listo: se actualizaron {tocados} producto(s) desde el Excel"
                              + (f" y {' y '.join(extra)}." if extra else "."))
    return redirect("catalogo:completar")


@rol_requerido(GERENTE)
def alimentos_sin_ficha(request):
    """Alimentos y snacks sin ficha técnica, y fichas incompletas (pedido de
    Oscar, 20/10/2026: que no vuelva a quedar oculto). Ver catalogo/recomendar.py."""
    from .recomendar import alimentos_sin_ficha as sin_ficha, fichas_incompletas

    empresa = empresa_actual(request)
    return render(request, "catalogo/sin_ficha.html", {
        "title": "Alimentos sin ficha técnica",
        "sin_ficha": sin_ficha(empresa),
        "incompletas": fichas_incompletas(empresa),
    })


# ---------------------------------------------------------------------------
# Reemplazar fotos por zip (17/12/2026). Reglas en catalogo/reemplazar_fotos.py.
# ---------------------------------------------------------------------------
_SAL_FOTOS = "catalogo.reemplazar_fotos"


@rol_requerido(GERENTE)
def fotos_reemplazar(request):
    """GET: subir el zip y ver los últimos cambios. POST con «archivo»: vista
    previa (no cambia nada). POST con «firma»: aplicar. POST con «accion»
    deshacer / borrar_anteriores y «lote»: sobre un lote ya aplicado."""
    from . import reemplazar_fotos as rf

    empresa = empresa_actual(request)
    if request.method == "POST":
        accion = request.POST.get("accion")
        lote = (request.POST.get("lote") or "")[:40]
        if accion == "deshacer" and lote:
            n = rf.deshacer(empresa, lote)
            messages.success(request, f"Listo: {n} producto(s) volvieron a su foto anterior.")
            return redirect("catalogo:fotos_reemplazar")
        if accion == "deshacer_uno" and lote and (request.POST.get("producto") or "").isdigit():
            n = rf.deshacer(empresa, lote, producto_id=int(request.POST["producto"]))
            if n:
                messages.success(request, "Listo: ese producto volvió a su foto anterior.")
            else:
                messages.info(request, "Ese producto ya no tenía la foto nueva: no se cambió nada.")
            return redirect(f"{request.path}?lote={lote}")
        if accion == "borrar_anteriores" and lote:
            n = rf.borrar_anteriores(empresa, lote)
            messages.success(request, f"Listo: se borraron {n} foto(s) anterior(es). Ya no se puede deshacer ese lote.")
            return redirect("catalogo:fotos_reemplazar")
        if request.POST.get("firma"):
            try:
                filas = signing.loads(request.POST["firma"], salt=_SAL_FOTOS, max_age=3600)
            except signing.BadSignature:
                messages.error(request, "La vista previa venció (dura una hora). Subí el zip de nuevo.")
                return redirect("catalogo:fotos_reemplazar")
            if request.POST.get("elegir"):                   # la vista previa deja escoger cuáles
                filas, dejar = rf.solo_elegidas(filas, request.POST.getlist("usar"))
                rf.soltar_pendientes(dejar)
                if not filas:
                    messages.info(request, "No marcaste ninguna foto nueva: todos los productos se quedan con la de hoy.")
                    return redirect("catalogo:fotos_reemplazar")
                if dejar:
                    messages.success(request, f"{len(dejar)} producto(s) se quedaron con la foto de hoy, como escogiste.")
            r = rf.aplicar(empresa, filas, usuario=request.user)
            if r["cambiadas"]:
                messages.success(request, f"Listo: se cambiaron {len(r['cambiadas'])} foto(s). Las anteriores se "
                                          "guardan hasta que las revisés.")
            for sku, motivo in r["fallaron"]:
                messages.error(request, f"{sku}: {motivo}")
            return redirect(f"{request.path}?lote={r['lote']}")
        archivo = request.FILES.get("archivo")
        if archivo is None:
            messages.error(request, "Elegí el .zip con las fotos.")
            return redirect("catalogo:fotos_reemplazar")
        rev = rf.revisar(empresa, archivo)
        return render(request, "catalogo/fotos_reemplazar_revision.html", {
            "title": "Revisar antes de cambiar las fotos", "rev": rev,
            "firma": signing.dumps(rf.a_firmar(rev), salt=_SAL_FOTOS),
        })
    return render(request, "catalogo/fotos_reemplazar.html", {
        "title": "Reemplazar fotos por zip", "lotes": rf.lotes(empresa),
        "abierto": request.GET.get("lote", ""),
    })
