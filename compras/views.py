import base64
import json
import logging
from decimal import Decimal, InvalidOperation

from django.contrib import messages
from django.core.exceptions import RequestDataTooBig, ValidationError
from django.core import signing
from django.http import HttpResponse, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_POST

from catalogo.models import TARIFA_GENERAL_IVA, Categoria, Producto
from catalogo.services import cambiar_precio
from core.imagenes import completar_foto, datos_foto, guardar_imagen_producto, url_imagen_producto
from core.models import Empresa, Sucursal
from core import bancos
from core.roles import GERENTE, rol_requerido
from core.tenancy import documento_de_empresa, empresa_actual

from . import services
from .models import Compra, Proveedor

logger = logging.getLogger(__name__)


def _generar_sku():
    """Código interno único con precisión de microsegundo; si por alguna
    razón ya existiera (reloj repetido), reintenta con un sufijo aleatorio."""
    from django.utils.crypto import get_random_string

    for _ in range(5):
        candidato = f"NP{timezone.now():%y%m%d%H%M%S%f}"
        if not Producto.objects.filter(sku=candidato).exists():
            return candidato
    return f"NP{get_random_string(12).upper()}"


# --- Validación de fotos subidas (auditoría 2026-07-28, hallazgo SEG-06) ---
#
# Antes se deducía la extensión del texto que mandaba el navegador
# (`data:image/XXX;base64`) y se escribía el archivo con ESE nombre, sin mirar
# el contenido ni limitar el tamaño. Tres agujeros:
#   1. Un cliente podía declarar `data:image/svg+xml` y subir un SVG con un
#      <script> dentro. Como MEDIA se sirve desde el mismo dominio del ERP,
#      abrir esa "foto" ejecutaba código con la sesión del usuario.
#   2. Igual con .html, .js o cualquier extensión inventada.
#   3. Sin tope de tamaño, un base64 grande llenaba el disco del servidor.
#
# Ahora no se le cree nada al cliente: el formato se deduce de los primeros
# bytes del archivo (la firma real), y solo se aceptan PNG, JPEG y WebP.
# Un SVG no tiene firma binaria: no pasa. Un HTML tampoco.
TAMANO_MAX_FOTO = 5 * 1024 * 1024  # 5 MB ya decodificados

# Firma binaria → extensión. Son los "números mágicos" del inicio del archivo.
_FIRMAS = (
    (b"\x89PNG\r\n\x1a\n", ".png"),
    (b"\xff\xd8\xff", ".jpg"),
)


def _extension_real(img_bytes):
    """Extensión deducida del CONTENIDO, o None si no es una imagen aceptada.

    Devolver None significa "esto no es una foto válida" y el llamador debe
    rechazarlo, no adivinar.
    """
    for firma, ext in _FIRMAS:
        if img_bytes.startswith(firma):
            return ext
    # WebP: "RIFF" + 4 bytes de tamaño + "WEBP"
    if img_bytes[:4] == b"RIFF" and img_bytes[8:12] == b"WEBP":
        return ".webp"
    return None


def _validar_foto(img_bytes):
    """Devuelve la extensión a usar. Lanza ValidationError si algo no cuadra.

    Si Pillow está instalado se añade una segunda verificación: que el archivo
    se pueda abrir realmente como imagen. No es obligatorio —la firma binaria
    ya cierra el vector de ejecución— pero atrapa archivos corruptos.
    """
    if len(img_bytes) > TAMANO_MAX_FOTO:
        raise ValidationError(
            f"La foto pesa más de {TAMANO_MAX_FOTO // (1024 * 1024)} MB. Usá una más liviana."
        )
    ext = _extension_real(img_bytes)
    if ext is None:
        raise ValidationError("El archivo no es una imagen PNG, JPG o WebP válida.")
    try:
        from io import BytesIO

        from PIL import Image  # opcional: si no está instalado, se omite
    except ImportError:
        return ext
    try:
        Image.open(BytesIO(img_bytes)).verify()
    except Exception as e:  # noqa: BLE001 — cualquier fallo aquí es "no es imagen"
        raise ValidationError("La imagen está dañada o no se puede leer.") from e
    return ext


@rol_requerido(GERENTE)
def nueva(request):
    """Pantalla para registrar mercadería nueva: buscar productos (con foto,
    como en el POS), poner cantidad y costo, y registrar. Todo en un solo
    paso: crea la compra y la recibe de inmediato (sube stock, recalcula
    costo promedio y genera el asiento), para minimizar pasos y errores."""
    empresa = empresa_actual(request)
    # ── EXCEPCIÓN DELIBERADA a la regla "solo en existencia" del 02/08/2026 ──
    # Acá NO se usa catalogo.consultas.productos_visibles, y no es un olvido.
    # Esta es la pantalla que hace que un producto agotado deje de estarlo.
    # Si el filtro se aplicara: un producto que llega a cero no se podría
    # seleccionar para recibirlo, así que su stock nunca subiría, así que
    # nunca volvería a aparecer en ninguna pantalla. Se agota una vez y
    # desaparece del sistema para siempre. Está verificado en
    # core/test_arquitectura.py para que nadie lo "corrija" por consistencia.
    productos = list(
        Producto.objects.filter(activo=True, empresa=empresa)
        .select_related("categoria")
        # `mascota` y `categoria__orden` viajan desde el 01/09/2026: la
        # pantalla filtra primero por animal y después por categoría, igual
        # que el POS y que el sitio web. Que las tres se recorran igual es lo
        # que hace que el personal no tenga que aprender tres pantallas.
        .values("id", "sku", "nombre", "codigo_barras", "costo_promedio",
                "stock_actual", "presentacion", "categoria__nombre",
                "categoria__orden", "mascota", "precio_venta", "imagen",
                "descripcion", "actualizado_en")
    )
    # Palabras de búsqueda (20/10/2026, catalogo/palabras_clave.py).
    from catalogo.palabras_clave import etiquetas_por_id
    etq = etiquetas_por_id(Producto.objects.filter(activo=True, empresa=empresa))
    # Costo de reposición (25/11/2026, catalogo/costos.py): lo que costó una
    # unidad pagada en la última compra. Es el costo que se propone al
    # agregar el producto (el promedio puede venir rebajado por un regalo y
    # registrar la factura a ese costo la falsearía) y con el que se calcula
    # el precio y la ganancia.
    from catalogo.costos import reposiciones
    repos = reposiciones(Producto.objects.filter(activo=True, empresa=empresa).only("id", "empresa_id"))
    for p in productos:
        p["etiquetas"] = etq.get(p["id"], "")
        rep_ = repos.get(p["id"])
        p["costo_reposicion"] = float(rep_) if rep_ else None
        p["costo_decidir"] = max(float(p["costo_promedio"]), p["costo_reposicion"] or 0)
        p["costo_promedio"] = float(p["costo_promedio"])
        p["precio_venta"] = float(p["precio_venta"])
        p["stock_actual"] = float(p["stock_actual"])
        p["categoria"] = p.pop("categoria__nombre") or "Sin categoría"
        # Sin categoría al final: 999 es mayor que cualquier `orden` del árbol.
        p["categoria_orden"] = p.pop("categoria__orden") or 999
        p["mascota"] = p.get("mascota") or ""
        p["presentacion"] = p.get("presentacion") or ""
        p["descripcion"] = p.get("descripcion") or ""
        completar_foto(p)
    # Control antes de comprar (05/11/2026, compras/control.py): la línea de
    # la compra avisa si el producto no se vende o ya sobra.
    from .control import avisos as avisos_compra
    aviso = avisos_compra(empresa, productos)
    for p in productos:
        p["aviso_compra"] = aviso.get(p["id"], "")
    proveedores = list(
        Proveedor.objects.filter(activo=True, empresa=empresa).values("id", "nombre").order_by("nombre")
    )
    # TODAS las categorías del árbol, no solo las que hoy tienen productos
    # (01/09/2026). Antes la lista se armaba a partir de `productos`, así que
    # una categoría recién creada y todavía vacía —"Alimento", por ejemplo— no
    # aparecía por ningún lado y no se le podía asignar nada. El pez que se
    # muerde la cola: para salir en la lista necesitaba productos, y para
    # tener productos necesitaba salir en la lista.
    categorias = [
        {
            "id": c.id,
            "nombre": c.nombre,
            "padre": c.padre.nombre if c.padre else "",
            "etiqueta": f"{c.padre.nombre} › {c.nombre}" if c.padre else c.nombre,
        }
        for c in Categoria.objects.select_related("padre").order_by("orden", "nombre")
    ]
    # Régimen tradicional (20/09/2026): el precio de venta lleva IVA adentro,
    # así que la calculadora de "gan. %" tiene que sumarlo; y la compra puede
    # traer IVA acreditable aparte del costo. En simplificado, factor 1.
    tradicional = empresa.regimen == Empresa.Regimen.TRADICIONAL
    return render(request, "compras/nueva.html", {
        "productos": productos,
        "proveedores": proveedores,
        "categorias": categorias,
        "tradicional": tradicional,
        "factor_iva": str(1 + TARIFA_GENERAL_IVA / 100) if tradicional else "1",
        "bancos": bancos.BANCOS,
    })


@rol_requerido(GERENTE)
@require_POST
def registrar(request):
    empresa = empresa_actual(request)
    try:
        datos = json.loads(request.body)
        sucursal = Sucursal.objects.filter(empresa=empresa, activa=True).first()
        if sucursal is None:
            return JsonResponse({"ok": False, "error": "No hay una sucursal activa configurada."}, status=400)

        proveedor_id = datos.get("proveedor_id")
        proveedor_nuevo = (datos.get("proveedor_nuevo") or "").strip()
        if proveedor_id:
            proveedor = Proveedor.objects.get(pk=proveedor_id, empresa=empresa)
        elif proveedor_nuevo:
            proveedor, _ = Proveedor.objects.get_or_create(empresa=empresa, nombre=proveedor_nuevo)
        else:
            return JsonResponse({"ok": False, "error": "Elegí un proveedor o escribí uno nuevo."}, status=400)

        lineas_in = datos.get("lineas", [])
        if not lineas_in:
            return JsonResponse({"ok": False, "error": "Agregá al menos un producto."}, status=400)
        lineas = []
        precios_nuevos = []
        for l in lineas_in:
            producto = Producto.objects.get(pk=l["producto_id"], empresa=empresa)
            # Precio de venta nuevo, si la pantalla lo calculó a partir del
            # margen que puso el usuario. Se aplica DESPUÉS de recibir la
            # compra (más abajo), nunca antes: si la recepción falla, el
            # precio tampoco tiene que haber cambiado.
            precio_nuevo = l.get("precio_venta")
            if precio_nuevo:
                precios_nuevos.append((producto, Decimal(str(precio_nuevo))))
            lineas.append({
                "producto": producto,
                "cantidad": l["cantidad"],
                # Los "12+1" del proveedor. Ausente = 0: las compras sin
                # bonificación siguen funcionando igual que siempre.
                "cantidad_bonificada": l.get("cantidad_bonificada") or 0,
                "costo_unitario": l["costo_unitario"],
            })

        # Crear y recibir en UNA transacción (auditoría 26/09/2026, INV-03):
        # antes eran dos, y si la recepción fallaba quedaba una compra
        # "borrador" suelta con su número gastado.
        compra = services.crear_y_recibir_compra(
            proveedor=proveedor,
            sucursal=sucursal,
            lineas=lineas,
            forma_pago=datos.get("forma_pago", "CON"),
            banco=str(datos.get("banco") or ""),
            factura_proveedor=datos.get("factura_proveedor", ""),
            usuario=request.user,
            iva=datos.get("iva") or 0,
            descuento=datos.get("descuento") or 0,
        )

        # Los precios, al final y uno por uno. Pasan por cambiar_precio para
        # que cada uno quede firmado en el historial; si uno falla —precio
        # igual al actual, por ejemplo— no arrastra a los demás ni tira abajo
        # una compra que ya entró bien al inventario.
        for producto, precio in precios_nuevos:
            try:
                cambiar_precio(
                    producto=producto, nuevo_precio=precio, usuario=request.user,
                    motivo=f"Recepción de mercadería {compra.numero}: margen aplicado al recibir",
                )
            except ValidationError as e:
                # El caso normal: el precio calculado es igual al que ya tenía.
                # No es un error, pero tampoco se calla (regla del proyecto,
                # verificada en core/test_arquitectura.py).
                logger.info("Precio de %s sin cambios en %s: %s", producto.sku, compra.numero, "; ".join(e.messages))
            except Exception:  # noqa: BLE001
                logger.exception("No se pudo actualizar el precio de %s en %s", producto.sku, compra.numero)
    except ValidationError as e:
        return JsonResponse({"ok": False, "error": " ".join(e.messages)}, status=400)
    except (json.JSONDecodeError, KeyError, Producto.DoesNotExist, Proveedor.DoesNotExist):
        return JsonResponse({"ok": False, "error": "Datos de compra inválidos."}, status=400)

    return JsonResponse({"ok": True, "numero": compra.numero, "total": float(compra.total_factura),
                         "etiquetas_url": reverse("impresion:etiquetas_compra", args=[compra.pk])})


@rol_requerido(GERENTE)
def anular(request, compra_id):
    """Anula (reversa) una compra recibida por error.

    GET muestra la compra y pide el motivo en la misma página (09/12/2026).
    Antes solo se llegaba desde «Actividad», con una ventana de `prompt()`, y
    esa pantalla muestra las últimas 40 compras: una compra duplicada de
    octubre (OC-00000026, el adorno de perros boxeando creado con doble
    clic) ya no se podía anular desde ningún lado."""
    compra = documento_de_empresa(Compra, request, pk=compra_id)
    if request.method != "POST":
        return render(request, "compras/anular.html", {
            "title": f"Anular {compra.numero}", "compra": compra,
            "lineas": compra.lineas.select_related("producto"),
        })
    try:
        services.anular_compra(compra=compra, motivo=request.POST.get("motivo", ""), usuario=request.user)
        messages.success(request, f"Compra {compra.numero} anulada: el inventario y la contabilidad se revirtieron.")
    except ValidationError as e:
        messages.error(request, " ".join(e.messages))
    return redirect("core:actividad")


@rol_requerido(GERENTE)
@require_POST
def producto_nuevo(request):
    """Alta rápida de un producto que nunca se había comprado antes (no
    existe todavía en el catálogo). Se usa desde 'Recibir mercadería' cuando
    el buscador no lo encuentra, para no obligar a pasar por el admin."""
    empresa = empresa_actual(request)
    # Foto pesada (04/12/2026): Oscar eligió una foto de ~2 MB y la pantalla
    # dijo «No se pudo conectar con el servidor». Django corta todo envío de
    # más de 2,5 MB (DATA_UPLOAD_MAX_MEMORY_SIZE) y respondía una página HTML
    # que el navegador no sabía leer. Ahora el navegador achica la foto antes
    # de mandarla (nueva.html, `achicarFoto`) y, si igual llega una enorme,
    # se explica en vez de fallar mudo. No se sube el límite global: protege
    # a todo el ERP de envíos gigantes.
    try:
        cuerpo = request.body
    except RequestDataTooBig:
        return JsonResponse({"ok": False, "error": "La foto pesa demasiado y el producto NO se creó. "
                                                   "Probá con otra foto o crealo sin foto y ponésela después "
                                                   "en Ajustes de inventario."}, status=400)
    try:
        datos = json.loads(cuerpo)
        nombre = (datos.get("nombre") or "").strip()
        if not nombre:
            return JsonResponse({"ok": False, "error": "Ponele un nombre al producto."}, status=400)
        precio_venta = Decimal(str(datos.get("precio_venta") or "0"))
        if precio_venta <= 0:
            return JsonResponse({"ok": False, "error": "Poné un precio de venta válido."}, status=400)

        # La categoría nueva puede colgar de una madre: así "Alimento seco"
        # entra debajo de "Alimento" y no como otra raíz suelta. Sin esto, cada
        # categoría creada desde acá ensuciaba el primer nivel del menú del
        # sitio, que es justo lo que se acaba de ordenar.
        categoria = None
        cat_nombre = (datos.get("categoria") or "").strip()
        if cat_nombre:
            madre = None
            madre_nombre = (datos.get("categoria_padre") or "").strip()
            if madre_nombre:
                madre = Categoria.objects.filter(nombre=madre_nombre).first()
            categoria, creada = Categoria.objects.get_or_create(
                nombre=cat_nombre,
                # `orden` heredado de la madre + 1 para que quede pegada a
                # ella; las raíces nuevas van al final (900).
                defaults={"padre": madre, "orden": (madre.orden + 1) if madre else 900},
            )
            if creada:
                logger.info("Categoría creada desde Recibir mercadería: %s (madre: %s)", cat_nombre, madre_nombre or "—")

        # Código interno autogenerado: el usuario no tiene que inventar un SKU.
        sku = _generar_sku()
        # Código de barras: el de fábrica si lo escanearon; si no, el
        # Producto le asigna el EAN-8 interno que empieza con 2 (auditoría
        # 26/09/2026, INV-02). Antes se copiaba el SKU "NP2609…" de 20
        # caracteres, que en la etiqueta de 35 mm la pistola no lee.
        codigo = (datos.get("codigo_barras") or "").strip()
        if codigo and Producto.objects.filter(codigo_barras=codigo).exists():
            return JsonResponse({"ok": False, "error": f"Ya hay un producto con el código {codigo}. "
                                                       "Búsquelo en la lista en vez de crearlo de nuevo."},
                                status=400)
        producto = Producto.objects.create(
            empresa=empresa, sku=sku, nombre=nombre, categoria=categoria,
            codigo_barras=codigo, presentacion=(datos.get("presentacion") or "").strip(),
            precio_venta=precio_venta,
            marca=(datos.get("marca") or "").strip()[:80],
            colores=str(datos.get("colores") or "")[:400],   # Producto.save lo deja «Rojo, Azul»
        )

        # Procesar foto si la hay (base64: "data:image/png;base64,...")
        #
        # Seguir sin foto cuando algo falla es una decisión razonable: el
        # producto ya se creó y bloquear la compra por una imagen sería peor
        # servicio. Lo que NO es razonable es no dejar rastro (auditoría
        # 2026-07-28, hallazgo BE-03): antes esto era un `except Exception:
        # pass` mudo, así que las fotos que no aparecían no tenían explicación
        # posible. Ahora el fallo queda en el log y el usuario recibe el aviso.
        foto_base64 = datos.get("foto_base64")
        aviso_foto = ""
        if foto_base64:
            try:
                _, data = foto_base64.split(",", 1)
                img_data = base64.b64decode(data, validate=True)
                ext = _validar_foto(img_data)  # rechaza SVG, HTML y archivos enormes
                # El nombre lo arma el servidor a partir del SKU: el cliente no
                # elige ni el nombre ni la extensión del archivo en disco.
                archivo = f"{producto.sku}{ext}"
                producto.imagen = guardar_imagen_producto(archivo, img_data)
                producto.save(update_fields=["imagen"])
            except ValidationError as e:
                aviso_foto = " ".join(e.messages)
                logger.warning("Foto rechazada para %s: %s", producto.sku, aviso_foto)
            except (ValueError, OSError):
                aviso_foto = "No se pudo guardar la foto. El producto quedó creado sin imagen."
                logger.exception("Fallo al guardar la foto de %s", producto.sku)

    except (json.JSONDecodeError, KeyError, TypeError, InvalidOperation):
        return JsonResponse({"ok": False, "error": "Datos de producto inválidos."}, status=400)
    except ValidationError as e:
        return JsonResponse({"ok": False, "error": " ".join(e.messages)}, status=400)

    return JsonResponse({
        "ok": True,
        "aviso": aviso_foto,  # vacío si la foto se guardó bien o no se mandó
        "producto": {
            "id": producto.id, "sku": producto.sku, "nombre": producto.nombre,
            "codigo_barras": producto.codigo_barras, "costo_promedio": 0.0,
            "costo_reposicion": None, "costo_decidir": 0.0,
            # El precio viaja de vuelta (12/10/2026): sin él, la tarjeta y la
            # línea de la compra mostraban "₡" vacío para el producto recién creado.
            "precio_venta": float(producto.precio_venta), "marca": producto.marca,
            "stock_actual": 0.0, "presentacion": producto.presentacion,
            "categoria": categoria.nombre if categoria else "Sin categoría",
            **datos_foto(producto),
        },
    })


# --------------------------------------------------------------------------
# Carga masiva desde Excel/CSV (auditoría 26/09/2026, INV-01) — ver
# compras/carga_masiva.py para las reglas.
# --------------------------------------------------------------------------
_SAL_CARGA = "compras.carga_masiva"
_VIGENCIA_CARGA = 3600  # una hora para revisar y confirmar


@rol_requerido(GERENTE)
def carga_masiva_plantilla(request):
    from . import carga_masiva

    r = HttpResponse(carga_masiva.plantilla_excel(),
                     content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
    r["Content-Disposition"] = 'attachment; filename="plantilla_mercaderia.xlsx"'
    return r


@rol_requerido(GERENTE)
def carga_masiva(request):
    """Paso 1: elegir proveedor y archivo. Paso 2 (POST): vista previa."""
    from . import carga_masiva as cm

    empresa = empresa_actual(request)
    proveedores = Proveedor.objects.filter(activo=True, empresa=empresa).order_by("nombre")
    ctx = {"proveedores": proveedores, "tradicional": empresa.regimen == Empresa.Regimen.TRADICIONAL,
           "columnas": cm.COLUMNAS, "margen_alimento": f"{cm.MARGEN_MINIMO_ALIMENTO:g}",
           "margen_otros": f"{cm.MARGEN_MINIMO_OTROS:g}", "bancos": bancos.BANCOS}
    if request.method != "POST":
        return render(request, "compras/carga_masiva.html", ctx)

    encabezado = {
        "proveedor_id": request.POST.get("proveedor_id") or "",
        "proveedor_nuevo": (request.POST.get("proveedor_nuevo") or "").strip(),
        "factura_proveedor": (request.POST.get("factura_proveedor") or "").strip(),
        "forma_pago": request.POST.get("forma_pago") if request.POST.get("forma_pago") in ("CON", "CRE") else "CON",
        "banco": request.POST.get("banco") or "",
        "iva": (request.POST.get("iva") or "0").strip() or "0",
        "descuento": (request.POST.get("descuento") or "0").strip() or "0",
    }
    ctx["encabezado"] = encabezado
    encabezado["banco"] = bancos.valido(encabezado["banco"]) if encabezado["forma_pago"] == "CON" else ""
    if encabezado["forma_pago"] == "CON" and not encabezado["banco"]:
        messages.error(request, "Decí de qué banco se pagó la factura (o elegí «Crédito del proveedor» "
                                "si se paga después).")
        return render(request, "compras/carga_masiva.html", ctx)
    # El IVA se escribe como se lee en la factura: «39.534,28». Antes se
    # convertía recién al confirmar y solo cambiando la coma por punto, así
    # que «39.534,28» daba «39.534.28», reventaba y el aviso decía apenas
    # «Datos inválidos» (02/10/2026, factura de Special Care). Ahora se lee
    # con el mismo lector de montos de la plantilla y, si no es un número,
    # se avisa en la vista previa con el valor que no se entendió.
    iva = cm._numero(encabezado["iva"])
    if iva is None or iva < 0:
        messages.error(request, f"El IVA de la factura «{encabezado['iva']}» no es un monto válido. "
                                "Escríbalo como sale en la factura, por ejemplo 39.534,28.")
        return render(request, "compras/carga_masiva.html", ctx)
    encabezado["iva"] = str(iva)
    descuento = cm._numero(encabezado["descuento"])
    if descuento is None or descuento < 0:
        messages.error(request, f"El descuento de la factura «{encabezado['descuento']}» no es un monto válido. "
                                "Escríbalo como sale en la factura, por ejemplo 878,50.")
        return render(request, "compras/carga_masiva.html", ctx)
    encabezado["descuento"] = str(descuento)
    archivo = request.FILES.get("archivo")
    if archivo is None:
        messages.error(request, "Elija el archivo de Excel o CSV.")
        return render(request, "compras/carga_masiva.html", ctx)
    if not (encabezado["proveedor_id"] or encabezado["proveedor_nuevo"]):
        messages.error(request, "Elija el proveedor o escriba uno nuevo.")
        return render(request, "compras/carga_masiva.html", ctx)
    # El .zip lleva las fotos (≈ 100 KB cada una en WebP): más espacio.
    tope_mb = 60 if cm.es_zip(archivo) else 5
    if archivo.size > tope_mb * 1024 * 1024:
        messages.error(request, f"El archivo pesa más de {tope_mb} MB. Divídalo en partes.")
        return render(request, "compras/carga_masiva.html", ctx)

    paquete = cm.abrir_paquete(archivo)
    if paquete.hoja is None or paquete.errores:
        revision = cm.Revision(errores_generales=paquete.errores or ["No se pudo leer el archivo."])
    else:
        revision = cm.revisar(empresa, paquete.hoja, fotos=paquete.fotos, descuento=descuento)
        revision.errores_generales[:0] = paquete.errores
    ctx["revision"] = revision
    if revision.valida:
        # Recién con todo en orden se suben las fotos a la espera: una vista
        # previa con errores no deja archivos sueltos en el bucket.
        cm.guardar_fotos_pendientes(revision, paquete)
        ctx["firma"] = signing.dumps({"filas": cm.a_datos(revision), "encabezado": encabezado},
                                     salt=_SAL_CARGA, compress=True)
    for f in revision.filas:
        f.foto_url = url_imagen_producto(f.foto) if f.foto else ""
    return render(request, "compras/carga_masiva.html", ctx)


@rol_requerido(GERENTE)
@require_POST
def carga_masiva_confirmar(request):
    """Paso 3: aplica EXACTAMENTE lo que se mostró en la vista previa."""
    from . import carga_masiva as cm

    try:
        datos = signing.loads(request.POST.get("firma") or "", salt=_SAL_CARGA, max_age=_VIGENCIA_CARGA)
    except signing.SignatureExpired:
        messages.error(request, "La vista previa venció (más de una hora). Suba el archivo de nuevo.")
        return redirect("compras:carga_masiva")
    except signing.BadSignature:
        messages.error(request, "No se pudo leer la vista previa. Suba el archivo de nuevo.")
        return redirect("compras:carga_masiva")
    empresa = empresa_actual(request)
    enc = datos["encabezado"]
    sucursal = Sucursal.objects.filter(empresa=empresa, activa=True).first()
    try:
        if sucursal is None:
            raise ValidationError("No hay una sucursal activa configurada.")
        if enc["proveedor_id"]:
            proveedor = Proveedor.objects.get(pk=enc["proveedor_id"], empresa=empresa)
        else:
            proveedor, _ = Proveedor.objects.get_or_create(empresa=empresa, nombre=enc["proveedor_nuevo"])
        compra = cm.aplicar(
            empresa=empresa, filas=datos["filas"], proveedor=proveedor, sucursal=sucursal,
            forma_pago=enc["forma_pago"], factura_proveedor=enc["factura_proveedor"], banco=enc.get("banco", ""),
            iva=cm._numero(enc["iva"]), usuario=request.user,
            descuento=cm._numero(enc.get("descuento", "0")) or 0,
        )
    except (ValidationError, Proveedor.DoesNotExist, InvalidOperation, TypeError) as e:
        mensaje = " ".join(e.messages) if isinstance(e, ValidationError) else "Datos inválidos."
        messages.error(request, f"No se cargó nada: {mensaje}")
        cm.borrar_pendientes(datos["filas"])
        return redirect("compras:carga_masiva")
    cm.borrar_pendientes(datos["filas"])
    return render(request, "compras/carga_masiva_listo.html", {"compra": compra, "lineas": compra.lineas.select_related("producto")})


# --------------------------------------------------------------------------
# Proveedores: contacto y entregas (26/11/2026). Ver compras/entregas.py.
# --------------------------------------------------------------------------
_SAL_PROVEEDORES = "compras.proveedores_excel"


def _ficha_proveedores(empresa, ahora):
    from .entregas import llegada, nombres_de_dias
    from .forms import ProveedorForm

    fichas = []
    for p in Proveedor.objects.filter(empresa=empresa).order_by("-activo", "nombre"):
        fichas.append({
            "p": p,
            "form": ProveedorForm(instance=p, prefix=f"p{p.pk}"),
            "llega": llegada(p, ahora),
            "pide": nombres_de_dias(p.dias_pedido),
            "entrega": nombres_de_dias(p.dias_entrega, "Lun a Sáb"),
            "whatsapp": "".join(c for c in p.telefono if c.isdigit())[-8:],
        })
    return fichas


@rol_requerido(GERENTE)
def proveedores(request):
    """Contacto, horario de entrega y cuándo llega un pedido de cada
    proveedor. Todo editable (pedido de Oscar, 26/11/2026)."""
    from .forms import ProveedorForm

    empresa = empresa_actual(request)
    abierto = None
    if request.method == "POST":
        pk = request.POST.get("proveedor")
        if pk == "nuevo":
            proveedor, prefijo = Proveedor(empresa=empresa), "nuevo"
        else:
            proveedor = Proveedor.objects.filter(pk=pk, empresa=empresa).first()
            if proveedor is None:
                messages.error(request, "Ese proveedor no existe.")
                return redirect("compras:proveedores")
            prefijo = f"p{proveedor.pk}"
        form = ProveedorForm(request.POST, instance=proveedor, prefix=prefijo)
        if form.is_valid():
            form.save()
            messages.success(request, f"{form.instance.nombre}: guardado.")
            return redirect(f"{reverse('compras:proveedores')}#prov-{form.instance.pk}")
        messages.error(request, "Revisá lo marcado en rojo.")
        abierto = form
    fichas = _ficha_proveedores(empresa, timezone.localtime())
    nuevo = ProveedorForm(prefix="nuevo", initial={"activo": True})
    if abierto is not None:
        if abierto.prefix == "nuevo":
            nuevo = abierto
        else:
            for f in fichas:
                if f["form"].prefix == abierto.prefix:
                    f["form"], f["abierto"] = abierto, True
    return render(request, "compras/proveedores.html", {
        "title": "Proveedores y entregas", "fichas": fichas, "nuevo": nuevo,
        "nuevo_abierto": abierto is not None and abierto.prefix == "nuevo",
    })


@rol_requerido(GERENTE)
@require_POST
def proveedores_importar(request):
    """Excel con una hoja por proveedor → vista previa → confirmar.
    Ver compras/entregas.py (usuario y contraseña no se importan)."""
    from . import entregas

    empresa = empresa_actual(request)
    lista = list(Proveedor.objects.filter(empresa=empresa).order_by("nombre"))
    if request.POST.get("accion") == "confirmar":
        try:
            hojas = signing.loads(request.POST.get("firma") or "", salt=_SAL_PROVEEDORES, max_age=3600)
        except signing.BadSignature:
            messages.error(request, "La vista previa venció. Subí el Excel de nuevo.")
            return redirect("compras:proveedores")
        por_id = {str(p.pk): p for p in lista}
        hechos = []
        for i, hoja in enumerate(hojas):
            destino = request.POST.get(f"destino_{i}", "no")
            if destino == "nuevo":
                proveedor = Proveedor(empresa=empresa, nombre=hoja["hoja"][:150])
            elif destino in por_id:
                proveedor = por_id[destino]
            else:
                continue
            cambios = entregas.aplicar(proveedor, hoja)
            if proveedor.pk is None:
                proveedor.save()
            hechos.append(f"{proveedor.nombre} ({len(cambios)} dato{'s' if len(cambios) != 1 else ''})")
        if hechos:
            messages.success(request, "Listo: " + ", ".join(hechos) + ".")
        else:
            messages.warning(request, "No se cargó nada: ninguna hoja tenía proveedor elegido.")
        return redirect("compras:proveedores")

    archivo = request.FILES.get("archivo")
    if archivo is None or not archivo.name.lower().endswith(".xlsx"):
        messages.error(request, "Elegí el Excel (.xlsx) con una hoja por proveedor.")
        return redirect("compras:proveedores")
    if archivo.size > 5 * 1024 * 1024:
        messages.error(request, "El archivo pesa más de 5 MB.")
        return redirect("compras:proveedores")
    try:
        hojas = entregas.leer_excel(archivo)
    except Exception:
        logger.exception("No se pudo leer el Excel de proveedores")
        messages.error(request, "No se pudo leer ese Excel.")
        return redirect("compras:proveedores")
    filas = []
    for i, h in enumerate(hojas):
        sugerido = entregas.adivinar_proveedor(h["hoja"], lista)
        e = h["entregas"]
        filas.append({
            "i": i, "hoja": h["hoja"], "sugerido": sugerido.pk if sugerido else None,
            "datos": [(entregas.ETIQUETAS.get(k, k), v) for k, v in h["datos"].items()],
            "pide": entregas.nombres_de_dias(e["dias_pedido"]) if e["dias_pedido"] else "",
            "entrega": entregas.nombres_de_dias(e["dias_entrega"]) if e["dias_entrega"] else "",
            "minimos": e["dias_minimos"], "hora": e["hora_limite"],
            "omitidos": h["omitidos"],
        })
    return render(request, "compras/proveedores_importar.html", {
        "title": "Cargar proveedores desde Excel", "filas": filas, "proveedores": lista,
        "firma": signing.dumps(hojas, salt=_SAL_PROVEEDORES, compress=True),
    })


@rol_requerido(GERENTE)
def pagar_proveedor(request, proveedor_id):
    """Pagarle a un proveedor lo que se le debe (16/12/2026, compras/pagos.py).

    Una sola página: cuánto se le debe, las compras a crédito, el formulario
    (monto, banco, fecha, comprobante) y los pagos ya hechos con «Anular»."""
    from datetime import date

    from . import pagos
    from .models import PagoProveedor

    empresa = empresa_actual(request)
    proveedor = get_object_or_404(Proveedor, pk=proveedor_id, empresa=empresa)
    if request.method == "POST":
        try:
            if request.POST.get("accion") == "anular":
                pago = get_object_or_404(PagoProveedor, pk=request.POST.get("pago"), proveedor=proveedor)
                pagos.anular_pago(pago=pago, motivo=request.POST.get("motivo", ""), usuario=request.user)
                messages.success(request, f"Pago {pago.numero} anulado: el saldo y la contabilidad se revirtieron.")
            else:
                try:
                    fecha = date.fromisoformat(request.POST.get("fecha") or "") if request.POST.get("fecha") else None
                except ValueError:
                    raise ValidationError("La fecha no es válida.")
                pago = pagos.registrar_pago(
                    empresa=empresa, proveedor=proveedor, monto=request.POST.get("monto"),
                    banco=request.POST.get("banco"), fecha=fecha, referencia=request.POST.get("referencia", ""),
                    nota=request.POST.get("nota", ""), usuario=request.user,
                )
                messages.success(request, f"Pago {pago.numero} registrado: ₡{pago.monto:,.0f} desde "
                                          f"{bancos.nombre(pago.banco)}.".replace(",", "."))
        except ValidationError as e:
            messages.error(request, " ".join(e.messages))
        return redirect("compras:pagar_proveedor", proveedor_id=proveedor.pk)
    proveedor.refresh_from_db()
    return render(request, "compras/pagar.html", {
        "title": f"Pagar a {proveedor.nombre}", "proveedor": proveedor, "bancos": bancos.BANCOS,
        "hoy": timezone.localdate().isoformat(),
        "creditos": proveedor.compras.filter(forma_pago=Compra.Pago.CREDITO, estado=Compra.Estado.RECIBIDA)
                    .order_by("-creado_en")[:15],
        "pagos": proveedor.pagos.select_related("usuario", "anulado_por")[:30],
    })
