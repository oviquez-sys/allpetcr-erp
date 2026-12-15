from pathlib import Path

from django.conf import settings
from django.contrib import messages
from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models import Q
from django.http import HttpResponse, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.utils.safestring import mark_safe
from django.views.decorators.http import require_http_methods, require_POST

from catalogo.codigos import aplicar_conversion, plan_de_conversion
from catalogo.consultas import productos_visibles
from catalogo.models import Categoria, Producto
from core.imagenes import completar_foto, datos_foto
from core.roles import CAJERO, GERENTE, es_gerente, rol_requerido
from core.tenancy import empresa_actual

from . import agotados as ag
from . import canasta
from . import reponer as rp
from .etiquetas import TOPE_ETIQUETAS, seleccionar_para_etiquetas, svg_barcode
from .forms import AjusteInventarioForm, DatosProductoForm, ExistenciaRealForm
from .services import registrar_movimiento

# Tope de tarjetas dibujadas de una vez. Igual que en el POS: más allá de esto
# el navegador de la caja se siente lento y nadie recorre 500 tarjetas a ojo
# —se busca o se escanea—.
TOPE_TARJETAS = 150


@rol_requerido(GERENTE)
def ajuste_inventario(request):
    """Pantalla vieja de ajuste (pedía la diferencia). Desde el 12/10/2026 la
    reemplaza "Ajustes de inventario"; el GET redirige allá para que un
    marcador viejo no lleve a la pantalla anterior. El POST se conserva para
    que nada que la use a mano se rompa de golpe."""
    if request.method != "POST":
        return redirect("inventario:ajustes")
    form = AjusteInventarioForm(request.POST or None, empresa=empresa_actual(request))
    if request.method == "POST" and form.is_valid():
        datos = form.cleaned_data
        referencia = f"AJ-{timezone.now():%Y%m%d-%H%M%S}"
        try:
            mov = registrar_movimiento(
                producto=datos["producto"],
                bodega=datos["bodega"],
                tipo="AJU",
                cantidad=datos["cantidad"],
                costo_unitario=datos["costo_unitario"] or 0,
                referencia=referencia,
                motivo=f"[{datos['tipo']}] {datos['motivo']}"[:200],
                usuario=request.user,
            )
            messages.success(
                request,
                f"Ajuste {referencia} registrado: {mov.cantidad:+} × {mov.producto.nombre}. "
                f"Stock resultante: {mov.stock_resultante}.",
            )
            return redirect("inventario:ajuste")
        except ValidationError as e:
            form.add_error(None, e)
    # Foto del producto elegido (20/09/2026): con ~500 nombres parecidos en
    # la lista, ver la foto evita ajustar el producto equivocado.
    fotos = {
        str(p.pk): {**datos_foto(p), "nombre": p.nombre, "stock": float(p.stock_actual)}
        for p in form.fields["producto"].queryset
    }
    return render(request, "inventario/ajuste.html", {
        "form": form, "title": "Ajuste de inventario", "fotos": fotos,
    })


# --------------------------------------------------------------------------
# Ajustes de inventario (12/10/2026, a pedido de Oscar)
# --------------------------------------------------------------------------
# Vive en Administración → Herramientas. Una lista para encontrar el producto
# (escáner, nombre o descripción) y una página por producto con tres cosas:
# cuántas hay, sus datos y su foto.

@rol_requerido(GERENTE)
def ajustes(request):
    empresa = empresa_actual(request)
    # ── EXCEPCIÓN DELIBERADA a la regla "solo en existencia" del 02/08/2026 ──
    # Esta lista existe para corregir: el producto que el sistema cree en cero
    # (y no lo está) y el inactivo que hay que volver a activar son justo los
    # que se vienen a buscar. Por eso ni se filtra por stock ni por activo.
    productos = list(
        Producto.objects.filter(empresa=empresa)
        .select_related("categoria")
        .order_by("-activo", "nombre")
    )
    return render(request, "inventario/ajustes.html", {
        "title": "Ajustes de inventario", "productos": productos,
    })


@rol_requerido(GERENTE)
def ajuste_producto(request, producto_id):
    empresa = empresa_actual(request)
    producto = get_object_or_404(Producto, pk=producto_id, empresa=empresa)
    accion = request.POST.get("accion") if request.method == "POST" else None

    form_existencia = ExistenciaRealForm(
        request.POST if accion == "existencia" else None, producto=producto, empresa=empresa,
    )
    form_datos = DatosProductoForm(request.POST if accion == "datos" else None, instance=producto)
    error_foto = ""

    if accion == "existencia" and form_existencia.is_valid():
        d = form_existencia.cleaned_data
        try:
            mov = registrar_movimiento(
                producto=producto, bodega=d["bodega"], tipo="AJU", cantidad=d["diferencia"],
                costo_unitario=d.get("costo_unitario") or 0,
                referencia=f"AJ-{timezone.now():%Y%m%d-%H%M%S}",
                motivo=f"[{d['tipo']}] {d['motivo']}"[:200], usuario=request.user,
            )
            messages.success(request, f"Existencia corregida: {_num(mov.cantidad, signo=True)} unidades. "
                                      f"Ahora el sistema dice {_num(mov.stock_resultante)}.")
            return redirect("inventario:ajuste_producto", producto_id=producto.pk)
        except ValidationError as e:
            form_existencia.add_error(None, e)

    elif accion == "datos" and form_datos.is_valid():
        from catalogo.services import cambiar_precio

        nuevo_precio = form_datos.cleaned_data["precio_venta"]
        # El precio se lee ANTES de guardar el formulario: save() refresca la
        # instancia y la comparación tiene que ser contra el precio de antes.
        cambio_precio = nuevo_precio != producto.precio_venta
        with transaction.atomic():  # datos y precio se guardan juntos o nada
            form_datos.save()
            if "publicar_web" in form_datos.changed_data:
                # Decidido a mano: la pantalla «Página web» ya no lo sugiere.
                Producto.objects.filter(pk=producto.pk, empresa=producto.empresa_id).update(web_revisado=True)
            if cambio_precio:
                cambiar_precio(producto=producto, nuevo_precio=nuevo_precio, usuario=request.user,
                               motivo="Cambio desde Ajustes de inventario")
        messages.success(request, "Datos guardados." + (" El cambio de precio quedó en su historial." if cambio_precio else ""))
        return redirect("inventario:ajuste_producto", producto_id=producto.pk)

    elif accion == "foto":
        error_foto = _guardar_foto_nueva(request, producto)
        if not error_foto:
            messages.success(request, "Foto cambiada. En el sitio se ve en la próxima visita.")
            return redirect("inventario:ajuste_producto", producto_id=producto.pk)

    producto.refresh_from_db()
    return render(request, "inventario/ajuste_producto.html", {
        "title": producto.nombre, "producto": producto,
        "form_existencia": form_existencia, "form_datos": form_datos, "error_foto": error_foto,
        "foto": datos_foto(producto),
        # Los últimos movimientos, para ver de dónde sale la existencia antes
        # de corregirla (¿una venta?, ¿una compra que no se registró?).
        "movimientos": producto.kardex.select_related("usuario").order_by("-fecha", "-id")[:8],
    })


def _num(valor, signo=False):
    """12.00 → "12"; 2.50 → "2.5". Las existencias casi siempre son enteras
    y "12.00 unidades" se lee como un error."""
    texto = format(valor.normalize(), "f")
    return ("+" + texto) if signo and valor > 0 else texto


def _guardar_foto_nueva(request, producto):
    """Guarda la foto subida. Devuelve "" si salió bien o el error a mostrar.

    El archivo lleva la fecha en el nombre (`<sku>-<fecha>.<ext>`): el sitio y
    Cloudflare guardan las fotos en caché hasta 30 días por dirección, así que
    con el mismo nombre de antes el cliente seguiría viendo la foto vieja.
    """
    from compras.views import _validar_foto  # misma validación que el alta rápida
    from core.imagenes import guardar_imagen_producto

    archivo = request.FILES.get("foto")
    if not archivo:
        return "Elegí una foto primero."
    contenido = archivo.read()
    try:
        ext = _validar_foto(contenido)
    except ValidationError as e:
        return " ".join(e.messages)
    nombre = f"{producto.sku}-{timezone.now():%Y%m%d%H%M%S}{ext}"
    producto.imagen = guardar_imagen_producto(nombre, contenido)
    producto.save(update_fields=["imagen", "actualizado_en"])
    return ""


@rol_requerido(CAJERO, GERENTE)
def etiquetas(request):
    """Etiquetas producto por producto, pensada para el conteo físico.

    El uso real (Oscar, 05/09/2026): se recorre la bodega con la pistola,
    se escanea un artículo, se compara lo que dice el sistema con lo que hay
    en el estante y se imprime la etiqueta de ese artículo antes de pasar al
    siguiente. Por eso la pantalla muestra foto, código y existencia, y por
    eso la cantidad se elige por producto y no para toda una tanda.

    **Muestra también los agotados**, a diferencia del resto del ERP (regla
    del 02/08/2026). En un conteo físico el producto en cero es justamente el
    que hay que ir a verificar: si el sistema dice cero y en el estante hay
    tres, ocultarlo es esconder el error que se salió a buscar. Es la misma
    razón por la que la pantalla de ajuste tampoco filtra por existencia.

    `?hoja=1` conserva la vista anterior: la hoja de etiquetas para imprimir
    en papel adhesivo desde el navegador, útil cuando hay que sacar una tanda
    grande de una sola categoría.
    """
    empresa = empresa_actual(request)

    if request.GET.get("hoja") == "1":
        return _hoja_de_etiquetas(request, empresa)

    productos = list(
        productos_visibles(empresa, incluir_agotados=True)
        .select_related("categoria")
        .values("id", "sku", "nombre", "codigo_barras", "precio_venta", "stock_actual",
                "presentacion", "marca", "categoria__nombre", "imagen",
                "descripcion", "actualizado_en", "etiqueta_impresa_en")
        .order_by("nombre")
    )
    # Palabras de búsqueda (20/10/2026, catalogo/palabras_clave.py).
    from catalogo.palabras_clave import etiquetas_por_id
    etq = etiquetas_por_id(productos_visibles(empresa, incluir_agotados=True))
    for p in productos:  # JSON-serializable + nombres de campo para el navegador
        p["etiquetas"] = etq.get(p["id"], "")
        p["precio_venta"] = float(p["precio_venta"])
        p["stock_actual"] = float(p["stock_actual"])
        p["categoria"] = p.pop("categoria__nombre") or "Sin categoría"
        p["presentacion"] = p.get("presentacion") or ""
        p["marca"] = p.get("marca") or ""
        p["codigo_barras"] = p.get("codigo_barras") or ""
        p["descripcion"] = p.get("descripcion") or ""
        # ISO o None: lo único que usa el navegador es si hay valor o no
        # (pendiente / ya impresa) — ver la nota larga en marcar_etiqueta.
        p["etiqueta_impresa_en"] = (
            p["etiqueta_impresa_en"].isoformat() if p["etiqueta_impresa_en"] else None
        )
        completar_foto(p)

    return render(request, "inventario/etiquetas.html", {
        "productos": productos,
        "puede_cambiar_precio": es_gerente(request.user),
        "tope": TOPE_TARJETAS,
        "sin_codigo": sum(1 for p in productos if not p["codigo_barras"]),
    })


@rol_requerido(CAJERO, GERENTE)
@require_POST
def marcar_etiqueta(request, producto_id):
    """Marca o desmarca a mano la etiqueta de UN producto como impresa.

    No imprime nada — es solo el estado que separa "pendiente" de "ya
    impresa" en la pantalla de Etiquetas. Existe para dos casos que la
    marca automática (al imprimir, en impresion.servicio) no cubre:
    productos que ya tenían su etiqueta puesta en el estante ANTES de que
    existiera este campo (Oscar los pone al día a mano, una vez), y
    corregir un marcado que quedó mal (una etiqueta que se mandó a
    imprimir pero salió en blanco, por ejemplo).
    """
    producto = get_object_or_404(
        productos_visibles(empresa_actual(request), incluir_agotados=True),
        pk=producto_id,
    )
    impresa = request.POST.get("impresa") == "1"
    producto.etiqueta_impresa_en = timezone.now() if impresa else None
    producto.save(update_fields=["etiqueta_impresa_en"])
    return JsonResponse({
        "ok": True,
        "impresa": impresa,
        "en": producto.etiqueta_impresa_en.isoformat() if producto.etiqueta_impresa_en else None,
    })


@rol_requerido(GERENTE)
@require_POST
def etiqueta_precio(request, producto_id):
    """Cambiar el precio desde Etiquetas (15/12/2026, Oscar: «que también pueda
    cambiarle el precio, de la forma más simple posible»).

    Pasa por `cambiar_precio`, así queda en el historial de precios como
    cualquier otro cambio. Y la etiqueta vuelve a «pendiente»: la que está
    pegada en el producto tiene el precio viejo. Solo el gerente: el cajero
    imprime etiquetas pero no decide precios. Precio con IVA, en colones
    enteros (es el que se ve en la etiqueta).
    """
    producto = get_object_or_404(
        productos_visibles(empresa_actual(request), incluir_agotados=True), pk=producto_id,
    )
    texto = "".join(ch for ch in request.POST.get("precio", "") if ch.isdigit())
    if not texto or int(texto) <= 0:
        return JsonResponse({"ok": False, "error": "Escribí el precio nuevo en colones, por ejemplo 1590."}, status=400)
    from catalogo.services import cambiar_precio
    try:
        with transaction.atomic():
            producto = cambiar_precio(producto=producto, nuevo_precio=int(texto), usuario=request.user,
                                      motivo="Desde Etiquetas")
            producto.etiqueta_impresa_en = None
            producto.save(update_fields=["etiqueta_impresa_en"])
    except ValidationError as e:
        return JsonResponse({"ok": False, "error": " ".join(e.messages)}, status=400)
    margen = producto.margen_pct
    return JsonResponse({
        "ok": True,
        "precio": float(producto.precio_venta),
        "margen": float(margen) if margen is not None else None,
    })


@rol_requerido(CAJERO, GERENTE)
@require_POST
def marcar_etiquetas_lote(request):
    """Lo mismo que marcar_etiqueta, para varios productos de una vez —
    la lista que está filtrada en pantalla en ese momento. Pensado para
    "ya imprimí/etiqueté todo esto, marcalo de una sola vez" en vez de
    producto por producto."""
    ids = request.POST.getlist("ids")
    impresa = request.POST.get("impresa") == "1"
    productos = productos_visibles(empresa_actual(request), incluir_agotados=True).filter(pk__in=ids)
    # Solo los que cambian de estado. Así el que ya estaba puesto conserva su
    # fecha, y la pantalla sabe exactamente qué revertir con «Deshacer»: el
    # 27/09/2026 un clic con el buscador vacío marcó el catálogo entero y no
    # había forma de volver atrás.
    cambian = productos.filter(etiqueta_impresa_en__isnull=impresa)
    ids_cambiados = list(cambian.values_list("pk", flat=True))
    valor = timezone.now() if impresa else None
    total = cambian.update(etiqueta_impresa_en=valor)
    return JsonResponse({"ok": True, "impresa": impresa, "total": total, "ids": ids_cambiados})


def _hoja_de_etiquetas(request, empresa):
    """Vista anterior: una hoja imprimible desde el navegador."""
    seleccion = seleccionar_para_etiquetas(empresa, request.GET)

    # Un SVG por producto, repetido por copia: generar el código de barras es
    # lo caro, repetir el mismo texto no.
    etiquetas_render = []
    for producto, copias in seleccion.pares:
        svg = mark_safe(svg_barcode(producto.codigo_barras))
        for _ in range(copias):
            etiquetas_render.append({
                "nombre": producto.nombre,
                "precio": producto.precio_venta,
                "sku": producto.sku,
                "svg": svg,
            })

    return render(request, "inventario/etiquetas_hoja.html", {
        "etiquetas": etiquetas_render,
        "total": len(etiquetas_render),
        "faltan_codigo": seleccion.faltan_codigo,
        "recortado": seleccion.recortado,
        "tope": TOPE_ETIQUETAS,
        "categorias": Categoria.objects.all().order_by("nombre"),
        "cat_actual": seleccion.categoria,
        "copias": seleccion.copias,
        "segun_stock": seleccion.segun_stock,
        "solo_faltantes": seleccion.solo_faltantes,
        "agotados": seleccion.agotados,
    })


@rol_requerido(GERENTE)
@require_http_methods(["GET", "POST"])
def codigos_barras(request):
    """Censo y conversión de los códigos de barras del catálogo.

    Vive dentro del ERP y no solo como comando de consola por una razón
    práctica: en la máquina de la tienda el antivirus bloquea los .bat, así
    que la consola no siempre está disponible. Esta pantalla corre en el
    proceso que ya está encendido.

    Qué hace: deja quietos los códigos que son un EAN legítimo —el de
    fábrica, que la caja lee del empaque sin pegar nada— y cambia el resto por
    un EAN-8 interno. El porqué del EAN-8 está en catalogo/codigos.py.
    """
    productos = list(
        productos_visibles(empresa_actual(request), incluir_agotados=True)
        .order_by("sku")
    )
    # Los códigos ocupados se miran en TODO el catálogo, incluidos los
    # productos inactivos: el escáner no sabe de estados, y dos productos con
    # el mismo código serían ambiguos en la caja.
    usados = set(Producto.objects.values_list("codigo_barras", flat=True))
    plan = plan_de_conversion(productos, usados)

    if request.method == "POST":
        if request.POST.get("confirmar") != "si":
            messages.warning(request, "No se cambió nada: falta confirmar.")
            return redirect("inventario:codigos")
        destino = Path(settings.BASE_DIR) / "codigos_anteriores.csv"
        cuantos = aplicar_conversion(plan, destino)
        messages.success(
            request,
            f"Listo: {cuantos} producto(s) recibieron código interno. "
            f"El respaldo del código anterior de cada uno quedó en {destino.name}.",
        )
        return redirect("inventario:codigos")

    return render(request, "inventario/codigos.html", {
        "conservados": plan["conservados"],
        "ya_internos": plan["ya_internos"],
        "cambios": plan["cambios"],
        "total": len(productos),
    })


def _filtros_reponer(request):
    desde, hasta, atajo = rp.leer_rango(request.GET)
    return {
        "desde": desde, "hasta": hasta, "atajo": atajo,
        "ver": request.GET.get("ver", "pedir") if request.GET.get("ver") in rp.VISTAS else "pedir",
        "proveedor": (request.GET.get("proveedor") or "").strip(),
        "cubrir": rp.leer_cubrir(request.GET),
    }


@rol_requerido(GERENTE)
def reponer(request):
    """Qué se vendió, qué se agotó y cuánto pedir: una sola pantalla
    (26/11/2026). Junta «Lo vendido», «Qué reponer» y «Agotados». Ver
    inventario/reponer.py.

    Solo gerente: lleva costos. El cajero se entera de los agotados en el POS
    y en el Inicio, sin costos.
    """
    empresa = empresa_actual(request)
    # Las decisiones (canasta, «No volver a pedir») van por
    # `reponer_canasta` desde el 11/12/2026; esta pantalla solo muestra.
    f = _filtros_reponer(request)
    d = rp.datos(empresa, f["desde"], f["hasta"], f["ver"], f["proveedor"], f["cubrir"])
    # Sinónimos para el buscador de la pantalla (11/12/2026): las mismas
    # palabras que usa la caja (catalogo/palabras_clave.py).
    if d["filas"]:
        from catalogo.palabras_clave import etiquetas_por_id
        etq = etiquetas_por_id(Producto.objects.filter(empresa=empresa, pk__in=[x["producto"].pk for x in d["filas"]]))
        for fila in d["filas"]:
            fila["etiquetas"] = etq.get(fila["producto"].pk, "")
    filtros = {k: v for k, v in {
        "ver": f["ver"], "proveedor": f["proveedor"], "cubrir": f["cubrir"] if f["cubrir"] != rp.COBERTURA else "",
    }.items() if v}
    rango = {"atajo": f["atajo"]} if f["atajo"] else {"desde": f["desde"].isoformat(), "hasta": f["hasta"].isoformat()}
    from urllib.parse import urlencode
    return render(request, "inventario/reponer.html", {
        "title": "Reponer",
        **d,
        "atajo": f["atajo"], "atajos": rp.ATAJOS_PANTALLA, "vistas": rp.VISTAS, "coberturas": rp.COBERTURAS,
        "por_decidir": ag.por_decidir(empresa),
        "hoy": timezone.localdate(),
        # Para armar los enlaces sin perder lo demás que se eligió.
        "qs_sin_ver": urlencode({**rango, **{k: v for k, v in filtros.items() if k != "ver"}}),
        "qs_sin_rango": urlencode(filtros),
        "qs": urlencode({**rango, **filtros}),
        "qs_sin_prov": urlencode({**rango, **{k: v for k, v in filtros.items() if k != "proveedor"}}),
        "pocos_dias": rp.POCOS_DIAS,
        "nombre_vista": rp.VISTAS[f["ver"]], "explica": rp.EXPLICA[f["ver"]],
        "canasta": canasta.resumen(empresa),
        "volver": request.get_full_path(),
    })


@rol_requerido(GERENTE)
@require_POST
def reponer_canasta(request):
    """Agregar, cambiar o sacar de la canasta del pedido, y «No volver a
    pedir» / «Volver a pedir» (11/12/2026, ver inventario/canasta.py). Con
    JavaScript responde JSON (static/js/canasta.js); sin él, vuelve a la misma
    pantalla."""
    from django.utils.http import url_has_allowed_host_and_scheme

    empresa = empresa_actual(request)
    accion = request.POST.get("accion", "")
    error = ""
    cantidad = None
    try:
        if accion == "poner":
            cantidad = canasta.poner(empresa, request.POST.get("producto"), request.POST.get("cantidad"),
                                     usuario=request.user)
        elif accion == "quitar":
            cantidad = canasta.poner(empresa, request.POST.get("producto"), 0)
        elif accion == "no_pedir":
            p = canasta.no_volver_a_pedir(empresa, request.POST.get("producto"), usuario=request.user,
                                          nota=request.POST.get("nota") or "")
            if request.headers.get("X-Requested-With") != "fetch":
                messages.success(request, f"{p.nombre}: no se vuelve a pedir.")
        elif accion == "volver_pedir":
            p = canasta.volver_a_pedir(empresa, request.POST.get("producto"), usuario=request.user)
            if request.headers.get("X-Requested-With") != "fetch":
                messages.success(request, f"{p.nombre} volvió a «Para pedir».")
        elif accion == "sacar":
            ids = [int(x) for x in request.POST.getlist("producto") if str(x).isdigit()]
            n = canasta.sacar(empresa, ids if ids else None)
            if request.headers.get("X-Requested-With") != "fetch":
                messages.success(request, f"Se sacaron {n} producto{'s' if n != 1 else ''} de la canasta.")
        else:
            error = "Acción desconocida."
    except ValidationError as e:
        error = " ".join(e.messages)
    if request.headers.get("X-Requested-With") == "fetch":
        return JsonResponse({"ok": not error, "error": error, "cantidad": cantidad, **canasta.resumen(empresa)},
                            status=400 if error else 200)
    if error:
        messages.error(request, error)
    volver = request.POST.get("volver") or ""
    if not url_has_allowed_host_and_scheme(volver, allowed_hosts={request.get_host()}):
        volver = reverse("inventario:reponer")
    return redirect(volver)


@rol_requerido(GERENTE)
def reponer_excel(request):
    empresa = empresa_actual(request)
    f = _filtros_reponer(request)
    r = HttpResponse(
        rp.excel(empresa, f["desde"], f["hasta"], f["ver"], f["proveedor"], f["cubrir"]),
        content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    )
    # Cada pestaña con su nombre de archivo (10/12/2026): todos se llamaban
    # «pedido_…» y era fácil abrir el de la pestaña anterior.
    nombre = rp.nombre_archivo(f["ver"], f["desde"], f["hasta"], f["proveedor"])
    r["Content-Disposition"] = f'attachment; filename="{nombre}"'
    return r


def _a_reponer(request, nombre, **fijos):
    """Las pantallas viejas («Agotados», «Lo vendido», «Qué reponer») llevan a
    «Reponer» con lo equivalente, para que ningún enlace guardado se rompa."""
    from urllib.parse import urlencode
    q = {k: v for k, v in request.GET.items() if k in ("atajo", "desde", "hasta", "proveedor")}
    q.update(fijos)
    return redirect(f"{reverse(nombre)}?{urlencode(q)}" if q else reverse(nombre))


@rol_requerido(GERENTE)
def agotados(request):
    # Desde el 11/12/2026 los agotados están dentro de «Para pedir», arriba.
    return _a_reponer(request, "inventario:reponer", ver="pedir")


@rol_requerido(GERENTE)
def agotados_excel(request):
    return _a_reponer(request, "inventario:reponer_excel", ver="pedir")


@rol_requerido(GERENTE)
def vendido(request):
    return _a_reponer(request, "inventario:reponer", ver="pedir")


@rol_requerido(GERENTE)
def vendido_excel(request):
    return _a_reponer(request, "inventario:reponer_excel", ver="pedir")


@rol_requerido(GERENTE)
def costos_regalias(request):
    """Productos cuyo costo quedó rebajado por un regalo del proveedor, y los
    que se venden por debajo de lo que cuesta reponerlos (25/11/2026, caso
    NutriSource Cat-Kitten). Solo lee. Ver catalogo/costos.py."""
    from catalogo.costos import DIFERENCIA_MINIMA_PCT, revision
    datos = revision(empresa_actual(request))
    return render(request, "inventario/costos_regalias.html", {
        "title": "Costos rebajados por regalías", **datos, "diferencia_minima": DIFERENCIA_MINIMA_PCT,
    })


@rol_requerido(CAJERO, GERENTE)
@require_http_methods(["GET", "POST"])
def vencimientos(request):
    """Escanear un producto y anotar su fecha de vencimiento (pedido de Oscar,
    24/10/2026). Ver inventario/vencimientos.py: cuánto queda de cada lote se
    calcula con la existencia, suponiendo que sale primero lo que vence primero.
    Cajero y gerente: no muestra costos."""
    from . import vencimientos as venc
    from .models import LoteVencimiento

    empresa = empresa_actual(request)
    vista = request.GET.get("ver", "30")
    if vista not in venc.VISTAS:
        vista = "30"

    if request.method == "POST":
        accion = request.POST.get("accion")
        if accion == "borrar":
            lote = get_object_or_404(LoteVencimiento, pk=request.POST.get("lote"), producto__empresa=empresa)
            pid = lote.producto_id
            lote.delete()
            messages.success(request, "Se borró esa fecha.")
            return redirect(f"{request.path}?ver={vista}&p={pid}")
        producto = get_object_or_404(Producto, pk=request.POST.get("producto"), empresa=empresa)
        try:
            lote, fecha = venc.registrar(producto, request.POST.get("fecha"), request.POST.get("cantidad"),
                                         usuario=request.user, nota=request.POST.get("nota", ""))
        except ValidationError as e:
            messages.error(request, " ".join(e.messages))
            return redirect(f"{request.path}?ver={vista}&p={producto.pk}&fecha={request.POST.get('fecha', '')}")
        messages.success(request, f"Listo: {request.POST.get('cantidad')} de «{producto.nombre}» vencen el {fecha:%d/%m/%Y}. "
                                  "Escaneá el siguiente.")
        # ok=1: vuelve con el foco en el escáner, listo para el siguiente.
        return redirect(f"{request.path}?ver={vista}&p={producto.pk}&ok=1")

    # Escaneo: código de barras o SKU exacto; si no, por nombre.
    producto, opciones = None, []
    codigo = (request.GET.get("codigo") or "").strip()
    if codigo:
        exactos = list(Producto.objects.filter(empresa=empresa).filter(Q(codigo_barras=codigo) | Q(sku__iexact=codigo))[:2])
        if len(exactos) == 1:
            return redirect(f"{request.path}?ver={vista}&p={exactos[0].pk}")
        from catalogo.palabras_clave import filtrar
        opciones = filtrar(Producto.objects.filter(empresa=empresa, activo=True), codigo, limite=12)
        if len(opciones) == 1:
            return redirect(f"{request.path}?ver={vista}&p={opciones[0].pk}")
        if not opciones:
            messages.error(request, f"No encontré ningún producto con «{codigo}».")
    if request.GET.get("p", "").isdigit():
        producto = Producto.objects.filter(empresa=empresa, pk=request.GET["p"]).select_related("categoria").first()

    ficha = venc.ficha_producto(producto) if producto else None
    if vista == "sin":
        lista = venc.sin_fecha(empresa)
    else:
        lista = venc.proximos(empresa, None if vista == "todos" else int(vista))
    return render(request, "inventario/vencimientos.html", {
        "title": "Fechas de vencimiento",
        "producto": producto, "ficha": ficha, "opciones": opciones, "codigo": codigo,
        "fecha_previa": request.GET.get("fecha", ""),
        "recien_guardado": request.GET.get("ok") == "1",
        "vista": vista, "vistas": venc.VISTAS, "lista": lista,
    })


# --------------------------------------------------------------------------
# Abrir cajas para vender por unidad (16/11/2026, a pedido de Oscar)
# --------------------------------------------------------------------------
# Se entra desde Recibir mercadería y desde Ajustes de inventario. Las reglas
# viven en inventario/empaques.py; acá solo se arma la pantalla.

@rol_requerido(GERENTE)
def abrir_lista(request):
    empresa = empresa_actual(request)
    # Solo activos: abrir una caja de un producto que ya no se vende no tiene
    # sentido. Sí aparecen los que están en cero, para poder configurarlos
    # antes de que llegue la mercadería; los ya configurados van primero.
    productos = list(
        Producto.objects.filter(empresa=empresa, activo=True)
        .select_related("categoria", "unidad_suelta")
        .order_by("nombre")
    )
    productos.sort(key=lambda p: p.unidad_suelta_id is None)
    return render(request, "inventario/abrir.html", {
        "title": "Abrir paquetes en sueltas", "productos": productos,
    })


def _bodegas(empresa):
    from .models import Bodega
    return list(Bodega.objects.filter(sucursal__empresa=empresa).order_by("nombre"))


@rol_requerido(GERENTE)
@require_http_methods(["GET", "POST"])
def abrir_producto(request, producto_id):
    from . import empaques

    empresa = empresa_actual(request)
    caja = get_object_or_404(Producto.objects.select_related("unidad_suelta"), pk=producto_id, empresa=empresa)
    bodegas = _bodegas(empresa)
    accion = request.POST.get("accion") if request.method == "POST" else None
    error = ""
    # Lo escrito vuelve a la pantalla si hubo un error (nadie quiere volver a
    # escribir el nombre del sobre porque el precio estaba vacío).
    previo = request.POST if request.method == "POST" else {}
    try:
        if accion == "crear":
            unidad = empaques.crear_unidad(
                empaque=caja, unidades=request.POST.get("unidades"),
                nombre=request.POST.get("nombre"), precio_venta=_decimal(request.POST.get("precio_venta")),
                codigo_barras=request.POST.get("codigo_barras", ""),
                presentacion=request.POST.get("presentacion", ""),
            )
            if not _abrir_una_si_pidio(request, caja, bodegas):
                messages.success(request, f"Listo: «{unidad.nombre}» quedó creado ({unidad.sku}). Ya podés abrir cajas.")
            return redirect("inventario:abrir_producto", producto_id=caja.pk)
        if accion == "configurar":
            # Pantalla simple (09/12/2026): dos preguntas y un botón. Si se
            # escaneó una suelta que ya existe se usa esa; si no, se crea con
            # el nombre sugerido. Y si hay paquetes, se abre 1 de una vez.
            codigo = (request.POST.get("codigo") or "").strip()
            if codigo:
                unidad = (Producto.objects.filter(empresa=empresa, codigo_barras=codigo).first()
                          or Producto.objects.filter(empresa=empresa, sku__iexact=codigo).first())
                if unidad is None:
                    raise ValidationError(f"No encontré ningún producto con el código «{codigo}». "
                                          "Si la suelta todavía no existe, dejá ese campo vacío y se crea sola.")
                empaques.vincular_unidad(empaque=caja, unidad=unidad, unidades=request.POST.get("unidades"))
            else:
                unidad = empaques.crear_unidad(
                    empaque=caja, unidades=request.POST.get("unidades"),
                    nombre=(request.POST.get("nombre") or "").strip() or empaques.nombre_para_unidad(caja),
                    precio_venta=_decimal(request.POST.get("precio_venta")),
                    codigo_barras=request.POST.get("codigo_barras", ""),
                    presentacion=request.POST.get("presentacion", ""),
                )
            if not _abrir_una_si_pidio(request, caja, bodegas, siempre=True):
                messages.success(request, f"Listo: 1 paquete = {caja.unidades_por_empaque} «{unidad.nombre}».")
            return redirect("inventario:abrir_producto", producto_id=caja.pk)
        if accion == "vincular":
            codigo = (request.POST.get("codigo") or "").strip()
            unidad = (Producto.objects.filter(empresa=empresa, codigo_barras=codigo).first()
                      or Producto.objects.filter(empresa=empresa, sku__iexact=codigo).first()) if codigo else None
            if unidad is None:
                raise ValidationError(f"No encontré ningún producto con el código «{codigo}». "
                                      "Si el sobre no está en el catálogo, crealo en «Es nuevo».")
            empaques.vincular_unidad(empaque=caja, unidad=unidad, unidades=request.POST.get("unidades"))
            if not _abrir_una_si_pidio(request, caja, bodegas):
                messages.success(request, f"Listo: al abrir esta caja entran unidades de «{unidad.nombre}».")
            return redirect("inventario:abrir_producto", producto_id=caja.pk)
        if accion == "abrir":
            bodega = next((b for b in bodegas if str(b.pk) == request.POST.get("bodega")), None)
            if bodega is None and len(bodegas) == 1:
                bodega = bodegas[0]
            if bodega is None:
                raise ValidationError("Elegí la bodega.")
            r = empaques.abrir_empaque(empaque=caja, cajas=request.POST.get("cajas"), bodega=bodega,
                                       usuario=request.user)
            messages.success(
                request,
                f"{r['referencia']}: se abrieron {_num(-r['salida'].cantidad)} caja(s) y entraron "
                f"{r['unidades']} unidades de «{r['entrada'].producto.nombre}». "
                f"Ahora hay {_num(r['salida'].stock_resultante)} caja(s) y {_num(r['entrada'].stock_resultante)} sueltas.",
            )
            return redirect("inventario:abrir_producto", producto_id=caja.pk)
        if accion == "deshacer":
            r = empaques.deshacer_apertura(referencia=request.POST.get("referencia"), usuario=request.user)
            messages.success(
                request,
                f"Se deshizo: salieron {_num(-r['sale'].cantidad)} «{r['sale'].producto.nombre}» y volvieron "
                f"{_num(r['vuelve'].cantidad)} «{r['vuelve'].producto.nombre}». Queda en el historial como {r['referencia']}.",
            )
            return redirect("inventario:abrir_producto", producto_id=caja.pk)
        if accion == "quitar":
            caja.unidad_suelta = None
            caja.unidades_por_empaque = None
            caja.save(update_fields=["unidad_suelta", "unidades_por_empaque", "actualizado_en"])
            messages.success(request, "Listo: esta caja ya no se abre en unidades. Lo que ya se abrió queda igual.")
            return redirect("inventario:abrir_producto", producto_id=caja.pk)
    except ValidationError as e:
        error = " ".join(e.messages)

    caja.refresh_from_db()
    unidad = caja.unidad_suelta
    return render(request, "inventario/abrir_producto.html", {
        "title": f"Abrir · {caja.nombre}", "caja": caja, "unidad": unidad, "error": error,
        "previo": previo, "bodegas": bodegas,
        "costo_unidad": empaques.costo_por_unidad(caja) if unidad else 0,
        "nombre_sugerido": previo.get("nombre") or empaques.nombre_para_unidad(caja),
        # Si este producto es la unidad de otro, casi seguro se quería abrir
        # el otro (así quedó al revés lo de las sabanillas el 07/12/2026).
        "es_unidad_de": list(caja.empaques.all()),
        "guia": empaques.guia_precio(caja),
        "abre_ahora": caja.stock_actual >= 1 and len(bodegas) == 1,
        "aperturas": empaques.aperturas(caja),
        # Otros productos que se abren en esta misma unidad (otra caja de
        # 24 del mismo sobre, por ejemplo): solo para que se sepa.
        "otras_cajas": list(unidad.empaques.exclude(pk=caja.pk)) if unidad else [],
    })


def _abrir_una_si_pidio(request, caja, bodegas, siempre=False):
    """«Guardar y abrir 1 ahora» (09/12/2026): configurar y abrir en un solo
    paso. Si no hay cajas, solo queda configurado. Devuelve si dejó mensaje."""
    from . import empaques

    if not (siempre or request.POST.get("y_abrir")) or len(bodegas) != 1:
        return False
    caja.refresh_from_db()
    if caja.stock_actual < 1:
        messages.info(request, "Quedó configurado. No se abrió ninguna porque no hay paquetes en existencia.")
        return True
    r = empaques.abrir_empaque(empaque=caja, cajas=1, bodega=bodegas[0], usuario=request.user)
    messages.success(
        request,
        f"Listo y abierto ({r['referencia']}): salió 1 «{caja.nombre}» y entraron {r['unidades']} "
        f"«{r['entrada'].producto.nombre}». Ahora hay {_num(r['salida'].stock_resultante)} paquete(s) y "
        f"{_num(r['entrada'].stock_resultante)} sueltas.",
    )
    return True


def _decimal(valor):
    """El precio llega de un <input type=number> (colones enteros, "1990")."""
    from decimal import Decimal, InvalidOperation
    texto = (valor or "").strip().replace("₡", "").replace(" ", "").replace(",", ".")
    try:
        return Decimal(texto or "0")
    except InvalidOperation:
        raise ValidationError("El precio no es un número.")
