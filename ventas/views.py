import json
import logging
import smtplib
from datetime import datetime
from decimal import InvalidOperation

from django.conf import settings
from django.contrib import messages
from django.core.exceptions import ValidationError
from django.core.mail import EmailMessage
from django.core.validators import validate_email
from django.db.models import Q
from django.utils import timezone
from django.db import IntegrityError
from django.http import JsonResponse
from django.shortcuts import redirect, render
from django.template.loader import render_to_string
from django.urls import reverse
from django.views.decorators.http import require_POST

from caja.services import sesion_abierta_de
from catalogo.consultas import productos_visibles
from catalogo.models import Producto
from catalogo.palabras_clave import etiquetas_por_id
from catalogo.por_kilo import aplica, precio_por_kilo
from manada import duracion as duracion_alimento
from manada.duracion import es_saco
from manada.exclusiones import es_alimento
from manada.models import Mascota
from core import bancos
from core.imagenes import completar_foto
from core.pdf import html_a_pdf, logo_data_uri
from core.roles import CAJERO, GERENTE, es_gerente, rol_requerido
from core.tenancy import documento_de_empresa, empresa_actual
from impresion import servicio as impresion
from impresion.servicio import ErrorDeImpresion

from . import cambios, services
from .cxc import registrar_abono
from .devoluciones import registrar_devolucion
from .models import Cliente, DocumentoCxC, FacturaVenta

logger = logging.getLogger(__name__)


@rol_requerido(CAJERO, GERENTE)
def pos(request):
    sesion = sesion_abierta_de(request.user)
    if not sesion:
        return redirect("caja:abrir")
    empresa = sesion.sucursal.empresa
    # Solo lo que hay en existencia (regla del 02/08/2026, ver
    # catalogo/consultas.py). Sin excepción y sin botón para ver los agotados:
    # el POS existe para cobrar, y el servicio de inventario rechaza cualquier
    # venta que deje el stock en negativo. Ofrecer en pantalla lo que la venta
    # va a rechazar solo produce un error a mitad del cobro, con el cliente
    # esperando.
    productos = _filas_pos(productos_visibles(empresa), con_tope=es_gerente(request.user))
    clientes = list(
        Cliente.objects.filter(activo=True, empresa=empresa)
        .values("id", "nombre", "limite_credito", "saldo", "email", "telefono", "identificacion")
    )
    # Buscador de cliente de la caja (15/12/2026, Oscar: «una barra de búsqueda
    # por nombre, teléfono o cualquier otro dato que tenga el sistema»). Las
    # mascotas van también: «el dueño de Cookie» es como muchos se acuerdan.
    mascotas = {}
    for cid, nombre in Mascota.objects.filter(cliente__empresa=empresa).values_list("cliente_id", "nombre"):
        mascotas.setdefault(cid, []).append(nombre)
    for c in clientes:
        c["mascotas"] = mascotas.get(c["id"], [])
        # La resta se hace en Decimal (regla de dinero del proyecto) y solo se
        # convierte a float al final, para no arrastrar imprecisión binaria.
        c["disponible"] = float(c["limite_credito"] - c["saldo"])
        c["limite_credito"] = float(c["limite_credito"])
        c["saldo"] = float(c["saldo"])
    # Se pasan como objetos Python; el filtro json_script del template los
    # serializa una sola vez (pasar json.dumps aquí los codificaba dos veces
    # y llegaban al navegador como texto en vez de lista).
    return render(request, "ventas/pos.html", {
        "sesion": sesion,
        "productos": productos,
        "clientes": clientes,
        "es_gerente": es_gerente(request.user),
        "bancos": bancos.BANCOS, "banco_sinpe": bancos.BANCO_SINPE,
        "plazo_cambios": cambios.PLAZO_CAMBIOS_DIAS,
        "tipos_identificacion": Cliente.TipoIdentificacion.choices,
        "como_nos_conocio": Cliente.ComoNosConocio.choices,
        "redondeo_maximo": int(services.REDONDEO_MAXIMO_GERENTE if es_gerente(request.user)
                               else services.REDONDEO_MAXIMO_CAJERO),
        "campana": _campana_pos(empresa),
        "pedidos_web_pendientes": _pedidos_web_pendientes(empresa).count(),
    })


def _campana_pos(empresa):
    """Lo que la caja necesita saber de la campaña vigente (16/11/2026), o
    None. Las reglas siguen en campanas/reglas.py: esto es solo para pintar."""
    from campanas import reglas
    from manada.services import regalia_para_nuevos

    c = reglas.vigente(empresa)
    datos = {"bienvenida": regalia_para_nuevos(empresa) is not None}
    if c is not None:
        datos.update({
            "nombre": c.nombre, "acepta": c.acepta(), "umbral": float(c.umbral_bono),
            "minima": float(c.compra_minima), "por_compra": c.numeros_compra, "bono": c.numeros_bono,
            "por_inscribirse": c.numeros_inscripcion, "sorteo": timezone.localtime(c.sorteo_en).strftime("%d/%m/%Y"),
        })
    return datos


def _pedidos_web_pendientes(empresa):
    from pedidos.por_confirmar import pendientes
    return pendientes(empresa)


def _filas_pos(queryset, con_tope=False):
    """Productos como los necesita el POS en el navegador (JSON).

    `con_tope` agrega a cada producto el descuento máximo que se le puede
    dar sin vender bajo costo (pedido de Oscar, 02/10/2026: saber hasta dónde
    ceder al negociar). Es el margen sobre el precio sin IVA, redondeado hacia
    abajo: un descuento de X % sobre el precio con IVA baja el precio sin IVA
    en el mismo X %, así que el margen ES el tope exacto, y redondear hacia
    arriba dejaría vender unos colones bajo costo.

    Solo para gerentes: el tope delata el costo, y el cajero no lo necesita
    porque sus descuentos ya están limitados (SEC-001)."""
    filas = list(
        queryset.select_related("categoria")
        .values("id", "sku", "nombre", "codigo_barras", "precio_venta",
                "stock_actual", "presentacion", "categoria__nombre", "imagen", "mascota",
                "descripcion", "actualizado_en", "peso_valor", "peso_unidad",
                "categoria__padre__nombre", "ficha_alimento_id", "ficha_alimento__tipo")
    )
    # Palabras de búsqueda (20/10/2026, catalogo/palabras_clave.py): con
    # ellas "comida perro cachorro" encuentra los "Puppy".
    etq = etiquetas_por_id(queryset)
    for p in filas:  # JSON-serializable + normalizar nombres de campos
        p["etiquetas"] = etq.get(p["id"], "")
        # Precio por kilo (19/10/2026, ver catalogo/por_kilo.py): solo
        # alimento, snacks y arena.
        peso_valor, peso_unidad = p.pop("peso_valor"), p.pop("peso_unidad")
        kilo = None
        # Alimento = no lleva el cupón de bienvenida (05/11/2026,
        # manada/exclusiones.py); el POS lo usa para no mostrarlo rebajado.
        tipo_ficha = p.pop("ficha_alimento__tipo")
        p["alimento"] = es_alimento(p["categoria__padre__nombre"] or p["categoria__nombre"], tipo_ficha)
        # Saco o bolsa de alimento seco (10/12/2026, manada/duracion.py): al
        # cobrar a un cliente se pregunta cuánto le dura.
        p["saco"] = es_saco(p["categoria__padre__nombre"] or p["categoria__nombre"], p["categoria__nombre"],
                            tipo_ficha, p.get("nombre"))
        if aplica(p["categoria__nombre"], p.pop("categoria__padre__nombre"), p.pop("ficha_alimento_id")):
            kilo = precio_por_kilo(p["precio_venta"], peso_valor, peso_unidad, p.get("presentacion"))
        p["por_kilo"], p["por_kilo_unidad"] = kilo if kilo else (None, "")
        p["precio_venta"] = float(p["precio_venta"])
        p["stock_actual"] = float(p["stock_actual"])
        p["categoria"] = p.pop("categoria__nombre") or "Sin categoría"
        p["presentacion"] = p.get("presentacion") or ""
        p["mascota"] = p.get("mascota") or ""
        p["descripcion"] = p.get("descripcion") or ""
        completar_foto(p)
    # Ofertas vigentes (04/11/2026): el POS muestra el precio tachado y la
    # caja la aplica sola. El cálculo es el mismo de registrar_venta
    # (catalogo/promociones.py), así el total en pantalla es el cobrado.
    from catalogo.promociones import precio_oferta, vigentes
    if filas:
        empresa_id = queryset.values_list("empresa_id", flat=True).first()
        promos = vigentes(empresa_id, productos=[p["id"] for p in filas]) if empresa_id else {}
    else:
        promos = {}
    for p in filas:
        item = promos.get(p["id"])
        oferta = precio_oferta(p["precio_venta"], item.pct) if item else None
        p["oferta"] = ({"precio": float(oferta), "pct": item.pct, "nombre": item.promocion.texto}
                       if oferta is not None and oferta < p["precio_venta"] else None)
    if con_tope:
        # Con el costo de reposición si es mayor que el promedio (25/11/2026,
        # catalogo/costos.py): un saco regalado por el proveedor bajaba el
        # promedio a la mitad y el tope decía 54 % donde había ~8 %.
        from catalogo.costos import costo_para_decidir, reposiciones, tope
        productos = list(queryset.select_related("empresa", "impuesto"))
        repos = reposiciones(productos)
        topes = {prod.pk: tope(prod, costo_para_decidir(prod, repos[prod.pk])) for prod in productos}
        for p in filas:
            p["tope"] = topes.get(p["id"])
    return filas


@rol_requerido(CAJERO, GERENTE)
def producto_por_codigo(request):
    """Busca en la base un código que el POS no tiene en su lista.

    El POS carga los productos al abrir la pantalla (auditoría 26/09/2026,
    VEN-05). Lo que se ingresó después —Francisco recibiendo mercadería desde
    el celular— no se podía escanear hasta recargar, y lo que el sistema tiene
    en 0 salía como «No encontré ese producto» aunque existiera. Ahora el POS
    pregunta acá antes de rendirse, y el mensaje dice la verdad."""
    codigo = (request.GET.get("q") or "").strip()
    sesion = sesion_abierta_de(request.user)
    if not codigo or sesion is None:
        return JsonResponse({"ok": False, "error": "Falta el código."}, status=400)
    empresa = sesion.sucursal.empresa
    qs = Producto.objects.filter(activo=True, empresa=empresa).filter(
        Q(codigo_barras=codigo) | Q(sku=codigo)
    )
    producto = qs.first()
    if producto is None:
        return JsonResponse({"ok": False, "existe": False,
                             "error": f"No hay ningún producto con el código {codigo}. "
                                      "Búsquelo por nombre, o pida que lo registren en «Recibir mercadería»."})
    if producto.stock_actual <= 0:
        return JsonResponse({"ok": False, "existe": True,
                             "error": f"«{producto.nombre}» existe, pero el sistema dice que hay 0. "
                                      "Un gerente tiene que registrar la entrada de mercadería "
                                      "(o un ajuste) antes de venderlo."})
    return JsonResponse({"ok": True, "producto": _filas_pos(qs.filter(pk=producto.pk),
                                                           con_tope=es_gerente(request.user))[0]})


@rol_requerido(CAJERO, GERENTE)
@require_POST
def cliente_rapido(request):
    """Crea un cliente desde el POS sin salir de la venta (FE-03, TIQ-03).

    Solo los datos que sirven hoy: nombre, identificación y correo (para
    mandarle el recibo). Nace sin crédito: dar crédito es una decisión del
    gerente y se hace en el admin."""
    sesion = sesion_abierta_de(request.user)
    if sesion is None:
        return JsonResponse({"ok": False, "error": "No tiene una caja abierta."}, status=400)
    try:
        datos = json.loads(request.body)
    except json.JSONDecodeError:
        return JsonResponse({"ok": False, "error": "Datos inválidos."}, status=400)
    nombre = (datos.get("nombre") or "").strip()[:150]
    if not nombre:
        return JsonResponse({"ok": False, "error": "Escriba el nombre del cliente."}, status=400)
    email = (datos.get("email") or "").strip()[:254]
    if email:
        try:
            validate_email(email)
        except ValidationError:
            return JsonResponse({"ok": False, "error": "Ese correo no parece válido."}, status=400)
    tipo = datos.get("tipo_identificacion") or ""
    if tipo not in Cliente.TipoIdentificacion.values:
        tipo = ""
    identificacion = (datos.get("identificacion") or "").strip()[:30]
    empresa = sesion.sucursal.empresa
    telefono = (datos.get("telefono") or "").strip()[:30]
    # Antes de crear, se busca por cédula, teléfono y correo (14/10/2026): la
    # misma persona con dos fichas parte su historial en dos.
    from manada.identificar import avisar_conflictos, avisar_si_mismo_nombre, identificar
    r = identificar(empresa, cedula=identificacion, telefono=telefono, correo=email)
    if r.cliente is not None:
        avisar_conflictos(r, "Caja · cliente nuevo")
        return JsonResponse({"ok": True, "ya_existia": True, "cliente": _cliente_json(r.cliente)})
    cliente = Cliente.objects.create(
        empresa=empresa, nombre=nombre, email=email, tipo_identificacion=tipo,
        identificacion=identificacion, telefono=telefono,
        como_nos_conocio=_como_nos_conocio(datos),
    )
    avisar_si_mismo_nombre(cliente, "Caja · cliente nuevo")
    return JsonResponse({"ok": True, "ya_existia": False, "cliente": _cliente_json(cliente)})


@rol_requerido(CAJERO, GERENTE)
def duracion_previa(request):
    """Para la ventanita «¿Cuánto le dura?» del POS (10/12/2026): lo que dijo
    este cliente la última vez de esos mismos alimentos, para proponerlo."""
    from manada.historial import puede_avisarle

    empresa = empresa_actual(request)
    rapidos = list(duracion_alimento.DIAS_RAPIDOS)
    # Desde el 11/12/2026 se pregunta también SIN cliente: entonces solo van
    # los botones rápidos y la caja ofrece el aviso pidiendo el WhatsApp.
    cliente = Cliente.objects.filter(pk=request.GET.get("cliente") or 0, empresa=empresa).first()
    if cliente is None:
        return JsonResponse({"ok": True, "dias": {}, "segun_compras": {}, "rapidos": rapidos,
                             "avisa": False, "telefono": ""})
    ids = [int(x) for x in (request.GET.get("p") or "").split(",") if x.strip().isdigit()][:20]
    productos = list(Producto.objects.filter(pk__in=ids, empresa=empresa))
    previos = duracion_alimento.anteriores(cliente, productos)
    # Lo que dice su historial de compras (11/12/2026): desde la 2.ª compra.
    segun = duracion_alimento.segun_compras(cliente, productos)
    return JsonResponse({"ok": True, "dias": {str(k): v for k, v in previos.items()}, "rapidos": rapidos,
                         "segun_compras": {str(k): v for k, v in segun.items()},
                         # ¿Ya se le puede escribir? Entonces la caja no vuelve a pedir el número.
                         "avisa": puede_avisarle(cliente) and bool(cliente.telefono),
                         "telefono": cliente.telefono})


@rol_requerido(CAJERO, GERENTE)
@require_POST
def aviso_alimento(request):
    """«Sí, avísenme» en la ventanita «¿Cuánto le dura?» (11/12/2026): con
    el WhatsApp (y el nombre si lo quiso dar) reconoce o crea al cliente y le
    da permiso SOLO para el aviso del alimento. La venta queda a su nombre."""
    sesion = sesion_abierta_de(request.user)
    if sesion is None:
        return JsonResponse({"ok": False, "error": "No tiene una caja abierta."}, status=400)
    empresa = sesion.sucursal.empresa
    try:
        datos = json.loads(request.body)
    except json.JSONDecodeError:
        return JsonResponse({"ok": False, "error": "Datos inválidos."}, status=400)
    cliente = None
    if datos.get("cliente_id"):
        cliente = Cliente.objects.filter(pk=datos.get("cliente_id"), empresa=empresa, activo=True).first()
        if cliente is None:
            return JsonResponse({"ok": False, "error": "No se encontró el cliente de la venta."}, status=400)
    try:
        cliente, nuevo = duracion_alimento.activar_avisos(
            empresa, telefono=str(datos.get("telefono") or ""), nombre=str(datos.get("nombre") or ""),
            cliente=cliente)
    except ValidationError as e:
        return JsonResponse({"ok": False, "error": " ".join(e.messages)}, status=400)
    return JsonResponse({"ok": True, "nuevo": nuevo, "cliente": _cliente_json(cliente, con_historial=True)})


@rol_requerido(CAJERO, GERENTE)
def cupon(request):
    """La casilla dorada del POS: cupón de la manada, o reconocer al cliente.

    - Un código (AP-…) se revisa como siempre. No lo marca usado: eso pasa
      solo al registrar la venta (ventas.services.registrar_venta).
    - Un teléfono, una cédula o un correo (14/10/2026) reconocen al cliente
      (manada.identificar: cédula → teléfono → correo). Si tiene su regalo
      de bienvenida sin usar, se aplica; si no, la venta igual queda a su
      nombre, sin descuento. Es lo que llena su historial de compras: sin
      esto, desde la segunda compra el miembro era "Consumidor final".
    """
    from manada.identificar import avisar_conflictos, identificar_texto, solo_digitos
    from manada.models import Cupon
    from manada.services import cupon_para_venta

    sesion = sesion_abierta_de(request.user)
    if sesion is None:
        return JsonResponse({"ok": False, "error": "No tiene una caja abierta."}, status=400)
    empresa = sesion.sucursal.empresa
    texto = (request.GET.get("codigo") or "").strip()
    es_dato_de_cliente = "@" in texto or len(solo_digitos(texto)) >= 8
    if not es_dato_de_cliente:
        try:
            c = cupon_para_venta(empresa, texto)
        except ValidationError as e:
            return JsonResponse({"ok": False, "error": " ".join(e.messages)}, status=400)
        return JsonResponse(_json_cupon(c))

    r = identificar_texto(empresa, texto)
    if r.cliente is None:
        return JsonResponse({"ok": False, "error": "No hay ningún cliente con ese dato. "
                                                   "Si quiere unirse, use 🐾 Unir."}, status=400)
    avisar_conflictos(r, "Caja")
    c = Cupon.objects.filter(cliente=r.cliente, tipo=Cupon.Tipo.BIENVENIDA).select_related("cliente").first()
    if c is not None and c.estado == "DISPONIBLE":
        return JsonResponse(_json_cupon(c))
    aviso = {"USADO": "Su regalo de bienvenida ya se usó.", "VENCIDO": "Su regalo de bienvenida venció."}.get(
        c.estado if c is not None else "", "")
    return JsonResponse({"ok": True, "codigo": None, "cliente": _cliente_json(r.cliente, con_historial=True),
                         "aviso": aviso})


def _json_cupon(c):
    return {"ok": True, "codigo": c.codigo, "porcentaje": float(c.porcentaje),
            "descripcion": c.descripcion, "excluye_alimentos": c.excluye_alimentos,
            "cliente": _cliente_json(c.cliente, con_historial=True)}


@rol_requerido(CAJERO, GERENTE)
@require_POST
def manada_rapido(request):
    """Une a la manada a un cliente que está en el mostrador (14/10/2026).

    Para quien no puede escanear el QR —celular viejo, persona mayor—: el
    cajero escribe nombre y WhatsApp, y el cupón queda aplicado a la venta en
    curso. Hace falta la casilla de que el cliente aceptó (Ley 8968): el
    cajero se lo pregunta de viva voz."""
    from manada.models import PerfilManada
    from manada.services import registrar_miembro

    sesion = sesion_abierta_de(request.user)
    if sesion is None:
        return JsonResponse({"ok": False, "error": "No tiene una caja abierta."}, status=400)
    try:
        datos = json.loads(request.body)
    except json.JSONDecodeError:
        return JsonResponse({"ok": False, "error": "Datos inválidos."}, status=400)
    if datos.get("acepto") is not True:
        return JsonResponse({"ok": False, "error": "Pregúntele al cliente si acepta que guardemos sus datos."},
                            status=400)
    if not (datos.get("nombre") or "").strip():
        return JsonResponse({"ok": False, "error": "Escriba el nombre del cliente."}, status=400)
    try:
        r = registrar_miembro(
            empresa=sesion.sucursal.empresa, nombre=datos.get("nombre") or "",
            telefono=datos.get("telefono") or "", email=datos.get("email") or "",
            acepta_promociones=datos.get("promos") is True, fuente="caja",
            origen=PerfilManada.Origen.CAJA,
        )
    except ValidationError as e:
        return JsonResponse({"ok": False, "error": " ".join(e.messages)}, status=400)
    # "¿Cómo nos conoció?" (05/11/2026): solo si nunca se había anotado.
    origen = _como_nos_conocio(datos)
    if origen and not r.cliente.como_nos_conocio:
        r.cliente.como_nos_conocio = origen
        r.cliente.save(update_fields=["como_nos_conocio"])
    # Campaña vigente (16/11/2026): si dijo que sí quiere participar, queda
    # inscrito en este mismo paso; así la compra que está por cobrarse ya le
    # da números. Es una casilla aparte de la de promociones.
    if datos.get("campana") is True:
        from campanas import reglas
        from campanas.models import Participante
        campana = reglas.que_acepta(sesion.sucursal.empresa)
        if campana is not None:
            reglas.inscribir(campana=campana, cliente=r.cliente, canal=Participante.Canal.TIENDA,
                             usuario=request.user, cliente_nuevo=r.cliente_nuevo, miembro_nuevo=r.perfil_nuevo,
                             origen_visita=r.cliente.get_como_nos_conocio_display() if r.cliente.como_nos_conocio else "")
    cupon = r.cupon
    return JsonResponse({
        "ok": True,
        "ya_era_miembro": not r.perfil_nuevo,
        "cliente": _cliente_json(r.cliente, con_historial=True),
        # En el mostrador sí se muestra el código aunque ya existiera: el
        # cliente está ahí en persona.
        "cupon": cupon.codigo if cupon is not None and cupon.estado == "DISPONIBLE" else "",
        "cupon_estado": cupon.estado_display if cupon is not None else "",
    })


def _como_nos_conocio(datos):
    v = str(datos.get("como_nos_conocio") or "")[:3]
    return v if v in Cliente.ComoNosConocio.values else ""


def _cliente_json(c, con_historial=False):
    datos = {"id": c.id, "nombre": c.nombre, "email": c.email,
             "limite_credito": float(c.limite_credito), "saldo": float(c.saldo),
             "disponible": float(c.limite_credito - c.saldo)}
    if con_historial:
        # Para que el cajero vea a quién reconoció: "🐾 María · 4 compras".
        from manada.historial import cantidad_de_compras
        datos["compras"] = cantidad_de_compras(c)
        datos["miembro"] = hasattr(c, "manada")
        # Campaña vigente (16/11/2026): ¿ya participa? ¿cuántos números lleva?
        from campanas.inscripcion import estado_de
        datos["campana"] = estado_de(c)
    return datos


@rol_requerido(CAJERO, GERENTE)
def campana_cliente(request):
    """¿El cliente elegido en la caja participa en la campaña vigente? Lo
    pregunta el POS cada vez que cambia el cliente de la venta."""
    from campanas.inscripcion import estado_de

    sesion = sesion_abierta_de(request.user)
    if sesion is None:
        return JsonResponse({"ok": False, "error": "No tiene una caja abierta."}, status=400)
    cliente = Cliente.objects.filter(pk=request.GET.get("cliente_id") or 0, activo=True,
                                     empresa=sesion.sucursal.empresa).first()
    if cliente is None:
        return JsonResponse({"ok": False, "error": "Ese cliente no existe."}, status=404)
    return JsonResponse({"ok": True, "id": cliente.pk, "nombre": cliente.nombre, **estado_de(cliente)})


@rol_requerido(CAJERO, GERENTE)
@require_POST
def campana_inscribir(request):
    """Inscribe en la campaña al cliente que ya está en la venta. Hace falta
    que el cliente haya dicho que sí (`acepto`): el cajero se lo pregunta. El
    permiso para publicidad viaja aparte (`promos`) y es opcional."""
    from campanas.inscripcion import inscribir_cliente
    from campanas.models import Participante

    sesion = sesion_abierta_de(request.user)
    if sesion is None:
        return JsonResponse({"ok": False, "error": "No tiene una caja abierta."}, status=400)
    try:
        datos = json.loads(request.body)
    except json.JSONDecodeError:
        return JsonResponse({"ok": False, "error": "Datos inválidos."}, status=400)
    if datos.get("acepto") is not True:
        return JsonResponse({"ok": False, "error": "Pregúntele al cliente si quiere participar y marque la casilla."},
                            status=400)
    cliente = Cliente.objects.filter(pk=datos.get("cliente_id") or 0, activo=True,
                                     empresa=sesion.sucursal.empresa).first()
    if cliente is None:
        return JsonResponse({"ok": False, "error": "Elija primero al cliente."}, status=400)
    try:
        r = inscribir_cliente(cliente=cliente, canal=Participante.Canal.TIENDA, usuario=request.user,
                              acepta_promociones=datos.get("promos") is True)
    except ValidationError as e:
        return JsonResponse({"ok": False, "error": " ".join(e.messages)}, status=400)
    return JsonResponse({"ok": True, "id": cliente.pk, "nombre": cliente.nombre, "participa": True,
                         "numeros": r.numeros, "ya_participaba": not r.creada})


@rol_requerido(CAJERO, GERENTE)
def pedidos_web(request):
    """Los pedidos del sitio que esperan cobro (WEB-12…), para cargarlos en
    la venta con un toque. POST con `cancelar` descarta uno."""
    from pedidos.models import PedidoPorConfirmar
    from pedidos.por_confirmar import cancelar

    sesion = sesion_abierta_de(request.user)
    if sesion is None:
        return JsonResponse({"ok": False, "error": "No tiene una caja abierta."}, status=400)
    empresa = sesion.sucursal.empresa
    if request.method == "POST":
        try:
            datos = json.loads(request.body)
            pedido = PedidoPorConfirmar.objects.get(empresa=empresa, numero=str(datos.get("cancelar") or ""))
            cancelar(pedido, motivo=str(datos.get("motivo") or "Cancelado en caja"))
        except (json.JSONDecodeError, PedidoPorConfirmar.DoesNotExist):
            return JsonResponse({"ok": False, "error": "Ese pedido no existe."}, status=400)
        except ValidationError as e:
            return JsonResponse({"ok": False, "error": " ".join(e.messages)}, status=400)
    filas = []
    for p in _pedidos_web_pendientes(empresa)[:40]:
        filas.append({
            "numero": p.numero, "nombre": p.cliente_nombre, "telefono": p.cliente_telefono,
            "cliente": _cliente_json(p.cliente, con_historial=True) if p.cliente_id else None,
            "entrega": p.entrega, "entrega_texto": p.get_entrega_display(),
            "zona": ", ".join(x for x in (p.canton, p.distrito) if x), "senas": p.senas, "nota": p.nota,
            "subtotal": float(p.subtotal_productos), "cuando": timezone.localtime(p.creado_en).strftime("%d/%m %I:%M %p"),
            "lineas": [{"producto_id": l.get("producto_id"), "sku": l.get("sku"), "nombre": l.get("nombre"),
                        "cantidad": l.get("cantidad")} for l in p.lineas],
        })
    return JsonResponse({"ok": True, "pedidos": filas})


@rol_requerido(CAJERO, GERENTE)
def historial(request):
    """Historial de ventas con buscador, para reimprimir o reenviar un
    tiquete (auditoría 26/09/2026, TIQ-03).

    Antes la única lista era «Actividad»: solo gerente, las últimas 40 y sin
    ningún enlace al tiquete. Un cajero no tenía cómo reimprimir. Acá el
    cajero ve y reimprime; devolver y anular siguen siendo del gerente."""
    from django.core.paginator import Paginator
    from django.db.models import Count

    from core.tenancy import empresa_actual

    empresa = empresa_actual(request)
    hoy = timezone.localdate()
    q = (request.GET.get("q") or "").strip()
    fecha_txt = request.GET.get("fecha")
    facturas = (
        FacturaVenta.objects.filter(empresa=empresa)
        .select_related("cliente", "usuario", "sesion_caja")
        .annotate(n_devoluciones=Count("devoluciones"))
        .order_by("-id")
    )
    fecha = None
    if q:
        # Un número suelto ("48") también encuentra FV-00000048.
        numero = f"FV-{int(q):08d}" if q.isdigit() else q
        facturas = facturas.filter(
            Q(numero__iexact=numero) | Q(numero__icontains=q) | Q(cliente__nombre__icontains=q)
            | Q(cliente__identificacion__icontains=q)
        )
    else:
        try:
            fecha = datetime.strptime(fecha_txt, "%Y-%m-%d").date() if fecha_txt else hoy
        except ValueError:
            fecha = hoy
        facturas = facturas.filter(creado_en__date=fecha)
    pagina = Paginator(facturas, 50).get_page(request.GET.get("pagina"))
    return render(request, "ventas/historial.html", {
        "pagina": pagina, "q": q, "fecha": fecha, "hoy": hoy,
        "es_gerente": es_gerente(request.user),
        "medios_cambiables": ("EFE", "TAR", "SIN"),
    })


@rol_requerido(CAJERO, GERENTE)
@require_POST
def vender(request):
    sesion = sesion_abierta_de(request.user)
    if not sesion:
        return JsonResponse({"ok": False, "error": "No tiene una caja abierta."}, status=400)
    clave_pos = None
    try:
        datos = json.loads(request.body)
        clave_pos = (str(datos.get("clave") or "").strip()[:40]) or None
        cliente = None
        if datos.get("cliente_id"):
            cliente = Cliente.objects.get(pk=datos["cliente_id"], activo=True, empresa=sesion.sucursal.empresa)
        comun = dict(
            permitir_bajo_costo=es_gerente(request.user),  # el gerente puede vender bajo costo
            permitir_descuento_alto=es_gerente(request.user),  # el gerente puede autorizar descuentos > 15% (SEC-001)
            permitir_regalia_alta=es_gerente(request.user),  # el gerente puede autorizar regalías > ₡5000 (SEC-006)
            pagos=datos.get("pagos"),
            clave_pos=clave_pos,
            monto_recibido=datos.get("recibido"),
            cupon=(str(datos.get("cupon") or "").strip()[:30] or None),
            sin_cliente=str(datos.get("sin_cliente") or "")[:2],
            redondeo=datos.get("redondeo") or 0,
            pedido_web=(str(datos.get("pedido_web") or "").strip()[:20] or None),
            banco_sinpe=str(datos.get("banco_sinpe") or "")[:3],
            envio_costo=datos.get("envio_costo") or 0,
        )
        dev = datos.get("devolucion")
        if dev:
            # Cambio o devolución desde la caja (24/11/2026, ventas/cambios.py).
            original = FacturaVenta.objects.get(pk=int(dev["factura_id"]), empresa=sesion.sucursal.empresa)
            devolucion, factura = cambios.registrar_cambio(
                sesion_caja=sesion, factura_original=original, devolver=dev.get("lineas") or [],
                tipo_motivo=str(dev.get("tipo_motivo") or "")[:3], motivo=str(dev.get("motivo") or "")[:200],
                lineas_nuevas=datos.get("lineas") or [], medio_pago=datos.get("medio_pago", ""),
                usuario=request.user, es_gerente=es_gerente(request.user), cliente=cliente, **comun,
            )
            if factura is None:
                return _respuesta_devolucion(devolucion)
        else:
            factura = services.registrar_venta(
                sesion_caja=sesion,
                lineas=datos.get("lineas", []),
                medio_pago=datos.get("medio_pago", ""),
                cliente=cliente,
                usuario=request.user,
                envio=datos.get("envio") or None,   # el Uber pagado junto con la compra (26/11/2026)
                **comun,
            )
    except FacturaVenta.DoesNotExist:
        return JsonResponse({"ok": False, "error": "No encontré la venta original del cambio."}, status=400)
    except ValidationError as e:
        return JsonResponse({"ok": False, "error": " ".join(e.messages)}, status=400)
    except IntegrityError:
        # Dos envíos del mismo cobro chocaron en la base (VEN-02): el otro ya
        # quedó guardado. Se contesta con esa venta; nunca se crea una segunda.
        factura = FacturaVenta.objects.filter(clave_pos=clave_pos).first() if clave_pos else None
        if factura is None:
            logger.exception("Error de integridad al registrar una venta")
            return JsonResponse({"ok": False, "error": "No se pudo registrar la venta. Intente de nuevo."}, status=400)
        return _respuesta_venta(factura, repetida=True)
    except (json.JSONDecodeError, KeyError, TypeError, ValueError, InvalidOperation):
        return JsonResponse({"ok": False, "error": "Datos de venta inválidos."}, status=400)
    except Producto.DoesNotExist:
        return JsonResponse({"ok": False, "error": "Uno de los productos ya no está a la venta (lo desactivaron). "
                                                   "Quítelo de la venta y vuelva a cobrar."}, status=400)
    except Cliente.DoesNotExist:
        return JsonResponse({"ok": False, "error": "Ese cliente ya no existe o está inactivo. Elija otro."}, status=400)

    # Un reenvío del mismo cobro (doble F1, la red que reintenta) trae la venta
    # que ya existía: se contesta igual, pero sin volver a imprimir.
    if getattr(factura, "repetida", False):
        return _respuesta_venta(factura, repetida=True)
    # ¿Cuánto le dura el saco? (10/12/2026). Va después de la venta y fuera
    # de su transacción: si esto fallara, la venta ya cobrada no se cae.
    if datos.get("duraciones"):
        try:
            duracion_alimento.registrar(factura=factura, duraciones=datos["duraciones"], usuario=request.user)
        except Exception:  # noqa: BLE001 — se registra y se sigue; ver comentario de arriba
            logger.exception("No se guardó la duración del alimento de %s", factura.numero)
    # Tiquete automático (decisión de Oscar, 05/09/2026): sale del rollo sin
    # que el cajero toque nada. Si la impresora falla —sin papel, apagada, el
    # cable flojo— la venta YA está registrada y NO se revierte por eso: se
    # avisa y el POS abre el tiquete en pantalla como respaldo. Anular una
    # venta buena porque no había papel sería mucho peor que un tiquete menos.
    #
    # Desde el 10/09/2026 el ERP corre en la nube y no ve la térmica: el
    # tiquete queda en una cola y lo saca el agente de la tienda. Por eso hay
    # que distinguir «impreso» de «encolado». Decirle al cajero «Tiquete
    # impreso» cuando en realidad quedó en cola sería mentirle: si el agente
    # está cerrado, él se entera cuando el cliente pide el comprobante.
    impreso, error_impresion, trabajo = False, "", None
    if settings.TIQUETE_AUTOMATICO:
        try:
            trabajo = impresion.imprimir_tiquete(factura, abrir_gaveta=_entra_efectivo(factura))
            impreso = True
        except ErrorDeImpresion as e:
            error_impresion = str(e)
            logger.warning("Venta %s registrada pero sin tiquete: %s", factura.numero, e)
    return _respuesta_venta(factura, impreso=impreso, error_impresion=error_impresion, trabajo=trabajo)


def _respuesta_devolucion(devolucion):
    """Devolución sin producto a cambio: el POS dice cuánto devolver y por
    dónde, y sale el comprobante (abre la gaveta si es efectivo)."""
    impreso, error_impresion, trabajo = False, "", None
    if settings.TIQUETE_AUTOMATICO:
        try:
            trabajo = impresion.imprimir_devolucion(devolucion)
            impreso = True
        except ErrorDeImpresion as e:
            error_impresion = str(e)
            logger.warning("Devolución %s registrada pero sin comprobante: %s", devolucion.numero, e)
    return JsonResponse({
        "ok": True, "devolucion": True, "numero": devolucion.numero, "total": float(devolucion.total),
        "efectivo": float(devolucion.reembolso_efectivo), "bancos": float(devolucion.reembolso_bancos),
        "cxc": float(devolucion.rebajado_cxc), "medio_original": devolucion.factura.get_medio_pago_display(),
        "venta": devolucion.factura.numero, "impreso": impreso, "encolado": trabajo is not None,
        "error_impresion": error_impresion,
        "trabajo_url": reverse("impresion:estado_trabajo", args=[trabajo.pk]) if trabajo else "",
    })


@rol_requerido(CAJERO, GERENTE)
def cambio_buscar(request):
    """La caja busca la compra de lo que el cliente trae (24/11/2026): por el
    código del producto, el número del tiquete o el WhatsApp / cédula."""
    sesion = sesion_abierta_de(request.user)
    if sesion is None:
        return JsonResponse({"ok": False, "error": "No tiene una caja abierta."}, status=400)
    ventas, como = cambios.buscar(sesion.sucursal.empresa, request.GET.get("q"))
    return JsonResponse({"ok": True, "ventas": ventas, "como": como, "plazo": cambios.PLAZO_CAMBIOS_DIAS,
                         "es_gerente": es_gerente(request.user)})


def _entra_efectivo(factura):
    """¿Esta venta mete plata a la gaveta? (19/10/2026, pedido de Oscar: que
    se abra sola SOLO con efectivo). Efectivo, o un pago mixto con una parte
    en efectivo. Tarjeta, SINPE y fiado no la abren. El envío (26/11/2026)
    también: si se cobró en efectivo o se le paga al mensajero de la gaveta."""
    if factura.envio > 0 and (factura.envio_medio == "EFE" or factura.envio_pago == "CAJ"):
        return True
    if factura.medio_pago == FacturaVenta.MedioPago.EFECTIVO:
        return factura.total > 0
    if factura.medio_pago == FacturaVenta.MedioPago.MIXTO:
        return factura.pagos.filter(medio="EFE", monto__gt=0).exists()
    return False


def _respuesta_venta(factura, *, impreso=False, error_impresion="", trabajo=None, repetida=False):
    """Lo que el POS necesita para cerrar la venta en pantalla: número, total,
    vuelto y cómo seguir el tiquete (reimprimir, enviar, ¿salió?)."""
    return JsonResponse({
        "ok": True,
        "repetida": repetida,
        "id": factura.pk,
        "numero": factura.numero,
        "total": float(factura.total),
        "envio": float(factura.envio),
        "envio_pago": factura.envio_pago,
        "envio_medio": factura.envio_medio,
        "vuelto": float(factura.vuelto) if factura.vuelto is not None else None,
        "recibido": float(factura.monto_recibido) if factura.monto_recibido is not None else None,
        "correo_cliente": factura.cliente.email if factura.cliente_id else "",
        "tiquete_url": reverse("ventas:tiquete", args=[factura.pk]),
        "reimprimir_url": reverse("impresion:tiquete", args=[factura.pk]),
        "enviar_url": reverse("ventas:factura_enviar", args=[factura.pk]),
        "cambiar_medio_url": reverse("ventas:cambiar_medio", args=[factura.pk])
        if factura.medio_pago in ("EFE", "TAR", "SIN") and not factura.envio else "",
        "impreso": impreso,
        # Por la cola del agente: lo único seguro es que quedó encolado. El POS
        # pregunta a `trabajo_url` si salió de verdad (TIQ-02).
        "encolado": trabajo is not None,
        "trabajo_url": reverse("impresion:estado_trabajo", args=[trabajo.pk]) if trabajo else "",
        "error_impresion": error_impresion,
        "agotados": [] if repetida else _agotados_en_la_venta(factura),
        "campana": _numeros_de_la_venta(factura),
        "pedido_web": getattr(factura, "pedido_web", None).numero if hasattr(factura, "pedido_web") else "",
        "cambio": _cambio_de_la_venta(factura),
    })


def _cambio_de_la_venta(factura):
    """Si la venta salió de un cambio: cuánto pagó lo devuelto y cuánto se
    le devolvió de más (lo nuevo valía menos)."""
    d = factura.devoluciones_aplicadas.first()
    if d is None:
        return None
    return {"numero": d.numero, "venta": d.factura.numero, "aplicado": float(d.aplicado_cambio),
            "diferencia": float(factura.total - d.aplicado_cambio),
            "efectivo": float(d.reembolso_efectivo), "bancos": float(d.reembolso_bancos)}


def _numeros_de_la_venta(factura):
    """El desglose que la caja muestra al terminar de cobrar: habituales,
    bono, total y cuántos lleva el cliente. None si la venta no dio números."""
    from campanas.reglas import saldo

    n = getattr(factura, "numeros_campana", None) if hasattr(factura, "numeros_campana") else None
    if n is None:
        return None
    return {"nombre": n.campana.nombre, "habituales": n.habituales, "bono": n.bono, "total": n.total,
            "monto": float(n.monto_evaluado), "lleva": saldo(n.participante)}


def _agotados_en_la_venta(factura):
    """Productos que esta venta dejó en cero (02/10/2026).

    El cajero es el primero en enterarse de que algo se acabó: el POS se lo
    muestra en el momento para que avise o lo anote. El aviso formal (la lista
    con decisión) lo abrió ya `registrar_movimiento`; esto solo lo hace
    visible en la caja. Sin costos: es pantalla de cajero.
    """
    return sorted({
        linea.producto.nombre
        for linea in factura.lineas.select_related("producto")
        if linea.producto.stock_actual == 0
    })


@rol_requerido(CAJERO, GERENTE)
def cambiar_medio(request, factura_id):
    """Corregir el medio de pago de una venta de la caja abierta (02/11/2026,
    pedido de Oscar): "la cliente iba a pagar con tarjeta y al final hizo un
    SINPE". Las reglas están en ventas/medio_pago.py."""
    from .medio_pago import CAMBIABLES, cambiar_medio_pago, se_puede_cambiar

    factura = documento_de_empresa(FacturaVenta.objects.select_related("sesion_caja", "cliente"), request,
                                   pk=factura_id)
    volver = (request.POST.get("volver") or request.GET.get("volver") or "").strip()
    if not (volver.startswith("/") and not volver.startswith("//")):
        volver = reverse("ventas:historial")
    error = ""
    if request.method == "POST":
        try:
            cambio = cambiar_medio_pago(factura=factura, nuevo=request.POST.get("nuevo", ""), usuario=request.user,
                                        motivo=request.POST.get("motivo", ""))
        except ValidationError as e:
            error = " ".join(e.messages)
        else:
            messages.success(request, f"La venta {factura.numero} quedó como {cambio.get_nuevo_display()}. "
                                      "Si querés, reimprimí el tiquete.")
            return redirect(volver)
    nombres = dict(FacturaVenta.MedioPago.choices)
    return render(request, "ventas/cambiar_medio.html", {
        "factura": factura, "porque_no": se_puede_cambiar(factura), "error": error, "volver": volver,
        "opciones": [(m, nombres[m]) for m in CAMBIABLES if m != factura.medio_pago],
        "elegido": request.POST.get("nuevo", ""), "motivo": request.POST.get("motivo", ""),
    })


@rol_requerido(CAJERO, GERENTE)
def tiquete(request, factura_id):
    factura = documento_de_empresa(
        FacturaVenta.objects.select_related("empresa", "sucursal", "cliente", "usuario")
        .prefetch_related("lineas__producto", "pagos"),
        request,
        pk=factura_id,
    )
    return render(request, "ventas/tiquete.html", {"f": factura})


@rol_requerido(CAJERO, GERENTE)
def factura(request, factura_id):
    """Versión de la venta para hoja carta/A4 o PDF: con logo y colores de
    marca. Pensada para enviar por correo o imprimir en impresora normal
    (a diferencia del tiquete, que es para impresora térmica angosta)."""
    f = documento_de_empresa(
        FacturaVenta.objects.select_related("empresa", "sucursal", "cliente").prefetch_related("lineas__producto"),
        request,
        pk=factura_id,
    )
    return render(request, "ventas/factura.html", {"f": f})


def _correo_configurado() -> bool:
    """¿Este servidor manda correos de verdad?

    Sin clave de correo, Django usa el backend de consola: "envía" a la
    terminal y no a nadie. En la computadora de desarrollo eso está bien; en
    la tienda significaba que la pantalla decía «enviado» y el cliente nunca
    recibía nada (auditoría 26/09/2026, TIQ-06)."""
    return not settings.EMAIL_BACKEND.endswith("console.EmailBackend") or settings.DEBUG


def _enviar_recibo(f, destinatario):
    """Arma y manda el recibo. Lanza OSError/SMTPException si el servicio de
    correo falla; quien llama decide cómo contarlo."""
    # El recibo va como PDF ADJUNTO, no como cuerpo del correo (02/09/2026).
    #
    # Antes el HTML del recibo era el cuerpo del mensaje. Se veía bien en el
    # navegador y descuadrado en Outlook, que dibuja los correos con el
    # motor de Word y no entiende flexbox: las columnas se montaban unas
    # sobre otras y el logo salía como un cuadrito roto.
    #
    # En PDF el diseño llega idéntico a cualquier cliente de correo, en el
    # celular y al imprimirlo. Y es lo que la gente espera de un recibo.
    html = render_to_string(
        "ventas/factura.html",
        {"f": f, "es_email": True, "logo_src": logo_data_uri()},
    )
    pdf = html_a_pdf(html)

    if pdf:
        cuerpo = render_to_string("ventas/correo_recibo.txt", {"f": f})
        correo = EmailMessage(
            subject=f"Tu recibo {f.numero} — {f.empresa.nombre}",
            body=cuerpo,
            to=[destinatario],
        )
        correo.attach(f"Recibo-{f.numero}.pdf", pdf, "application/pdf")
    else:
        # Sin Chromium instalado se manda como antes: feo pero llega.
        # Ver core/pdf.py para el porqué de no abortar.
        logger.warning("Recibo %s enviado sin PDF: Chromium no disponible.", f.numero)
        correo = EmailMessage(
            subject=f"Tu recibo {f.numero} — {f.empresa.nombre}",
            body=html,
            to=[destinatario],
        )
        correo.content_subtype = "html"
    correo.send(fail_silently=False)


@rol_requerido(CAJERO, GERENTE)
@require_POST
def factura_enviar(request, factura_id):
    """Manda el recibo a color por correo, en vez de solo poder verlo en
    pantalla. Reusa la misma plantilla, oculta el botón de imprimir/enviar
    (que no tiene sentido dentro de un correo) con es_email=True.

    Contesta en JSON si la llamada viene del POS (26/09/2026, TIQ-03): así se
    manda desde la misma pantalla de cobro, sin salir de la venta. El correo
    va en su propia petición, DESPUÉS de cobrar: si falla, la venta ya está
    hecha y no se toca."""
    f = documento_de_empresa(
        FacturaVenta.objects.select_related("empresa", "sucursal", "cliente").prefetch_related("lineas__producto"),
        request,
        pk=factura_id,
    )
    destinatario = (request.POST.get("destinatario") or "").strip()
    quiere_json = "application/json" in request.headers.get("Accept", "")
    ctx = {"f": f}

    def responder(error="", status=200):
        if quiere_json:
            return JsonResponse({"ok": not error, "error": error, "enviado_a": destinatario}, status=status)
        if error:
            ctx["enviado_error"] = error
        else:
            ctx["enviado_ok"] = True
            ctx["enviado_a"] = destinatario
        return render(request, "ventas/factura.html", ctx, status=status)

    # El código de estado tiene que decir la verdad (auditoría 2026-07-28,
    # hallazgo BE-07). Antes se respondía 200 en los tres casos —éxito, fallo
    # del servidor de correo y falta de destinatario— y el problema se
    # señalaba solo con una variable de contexto. Consecuencia: ningún
    # monitoreo externo podía detectar que las facturas habían dejado de
    # salir, y en una venta a crédito una factura no entregada debilita la
    # posición de cobro. El mensaje en pantalla sigue siendo igual de amable;
    # lo que cambia es lo que la máquina reporta.
    if not destinatario:
        return responder("Falta el correo del destinatario.", 400)
    try:
        validate_email(destinatario)
    except ValidationError:
        return responder("Ese correo no parece válido. Revíselo.", 400)
    if not _correo_configurado():
        logger.error("Recibo %s NO enviado: el servidor no tiene correo configurado.", f.numero)
        return responder("El envío de correos no está configurado en el servidor. "
                         "Avísele al administrador; mientras tanto, imprima el tiquete.", 503)
    try:
        _enviar_recibo(f, destinatario)
    except (smtplib.SMTPException, OSError) as e:
        # 502: el fallo no es del usuario ni de esta aplicación, sino del
        # servicio de correo del que dependemos.
        logger.exception("No se pudo enviar la factura %s a %s", f.numero, destinatario)
        return responder(f"No se pudo enviar el correo: {e}", 502)

    # Si el cliente no tenía correo guardado, se le guarda: la próxima vez ya
    # aparece puesto.
    if f.cliente_id and not f.cliente.email:
        Cliente.objects.filter(pk=f.cliente_id).update(email=destinatario)
    return responder()


# ---------------------------------------------------------------------------
# Factura proforma (11/12/2026, ventas/proformas.py)
# ---------------------------------------------------------------------------

@rol_requerido(CAJERO, GERENTE)
@require_POST
def proforma_crear(request):
    """El botón «Proforma» de la caja: arma la proforma con el carrito (no
    cobra nada ni lo vacía) y devuelve dónde verla."""
    from . import proformas

    sesion = sesion_abierta_de(request.user)
    if sesion is None:
        return JsonResponse({"ok": False, "error": "No tiene una caja abierta."}, status=400)
    empresa = sesion.sucursal.empresa
    try:
        datos = json.loads(request.body)
    except json.JSONDecodeError:
        return JsonResponse({"ok": False, "error": "Datos inválidos."}, status=400)
    cliente = None
    if datos.get("cliente_id"):
        cliente = Cliente.objects.filter(pk=datos.get("cliente_id"), empresa=empresa).first()
    correo = (datos.get("correo") or "").strip()
    if correo:
        try:
            validate_email(correo)
        except ValidationError:
            return JsonResponse({"ok": False, "error": "Ese correo no parece válido."}, status=400)
    gerente = es_gerente(request.user)
    try:
        p = proformas.crear(
            empresa=empresa, sucursal=sesion.sucursal, lineas=datos.get("lineas") or [], usuario=request.user,
            cliente=cliente, nombre=datos.get("nombre") or "", correo=correo, nota=datos.get("nota") or "",
            permitir_bajo_costo=gerente, permitir_descuento_alto=gerente, permitir_regalia_alta=gerente,
        )
    except ValidationError as e:
        return JsonResponse({"ok": False, "error": " ".join(e.messages)}, status=400)
    return JsonResponse({"ok": True, "numero": p.numero, "url": reverse("ventas:proforma", args=[p.pk])})


def _contexto_proforma(p, **extra):
    from .proformas import VALIDEZ_DIAS
    return {"f": p, "es_proforma": True, "validez_dias": VALIDEZ_DIAS, **extra}


@rol_requerido(CAJERO, GERENTE)
def proforma(request, proforma_id):
    """La proforma con el diseño de la factura digital: para imprimir,
    guardar como PDF o mandar por correo."""
    from .models import Proforma
    p = documento_de_empresa(Proforma.objects.select_related("empresa", "sucursal", "cliente"),
                             request, pk=proforma_id)
    return render(request, "ventas/factura.html", _contexto_proforma(p))


@rol_requerido(CAJERO, GERENTE)
@require_POST
def proforma_enviar(request, proforma_id):
    """Igual que `factura_enviar`, con la proforma en PDF adjunto."""
    from .models import Proforma
    p = documento_de_empresa(Proforma.objects.select_related("empresa", "sucursal", "cliente"),
                             request, pk=proforma_id)
    destinatario = (request.POST.get("destinatario") or "").strip()

    def responder(error="", status=200):
        ctx = _contexto_proforma(p)
        ctx.update({"enviado_error": error} if error else {"enviado_ok": True, "enviado_a": destinatario})
        return render(request, "ventas/factura.html", ctx, status=status)

    try:
        validate_email(destinatario)
    except ValidationError:
        return responder("Ese correo no parece válido. Revíselo.", 400)
    if not _correo_configurado():
        logger.error("Proforma %s NO enviada: el servidor no tiene correo configurado.", p.numero)
        return responder("El envío de correos no está configurado en el servidor. "
                         "Mientras tanto, imprímala o guárdela como PDF desde «Imprimir».", 503)
    html = render_to_string("ventas/factura.html", _contexto_proforma(p, es_email=True, logo_src=logo_data_uri()))
    pdf = html_a_pdf(html)
    correo = EmailMessage(subject=f"Proforma {p.numero} — {p.empresa.nombre}",
                          body=(f"Hola{' ' + p.nombre_cliente.split()[0] if p.nombre_cliente else ''}, "
                                f"adjuntamos la proforma {p.numero}, válida hasta el {p.valida_hasta:%d/%m/%Y}.\n\n"
                                f"{p.empresa.nombre}") if pdf else html,
                          to=[destinatario])
    if pdf:
        correo.attach(f"Proforma-{p.numero}.pdf", pdf, "application/pdf")
    else:
        correo.content_subtype = "html"
    try:
        correo.send(fail_silently=False)
    except (smtplib.SMTPException, OSError) as e:
        logger.exception("No se pudo enviar la proforma %s a %s", p.numero, destinatario)
        return responder(f"No se pudo enviar el correo: {e}", 502)
    if not p.correo:
        type(p).objects.filter(pk=p.pk).update(correo=destinatario)
    return responder()


@rol_requerido(GERENTE)
@require_POST
def anular(request, factura_id):
    """Anula (reversa) una venta desde el sistema, con motivo obligatorio."""
    factura = documento_de_empresa(FacturaVenta, request, pk=factura_id)
    try:
        services.anular_factura(
            factura=factura, motivo=request.POST.get("motivo", ""), usuario=request.user,
        )
        messages.success(request, f"Venta {factura.numero} anulada: el inventario y la caja se revirtieron.")
    except ValidationError as e:
        messages.error(request, " ".join(e.messages))
    # Vuelve a la pantalla desde donde se anuló (Actividad o el Historial).
    # Solo rutas internas: un "volver" con http:// sería un redirector abierto.
    volver = (request.POST.get("volver") or "").strip()
    if volver.startswith("/") and not volver.startswith("//"):
        return redirect(volver)
    return redirect("core:actividad")


@rol_requerido(CAJERO, GERENTE)
def devolver(request, factura_id):
    """Formulario para devolver solo algunos productos (o algunas unidades)
    de una venta, aunque sea días después. Distinto de anular: la factura
    sigue vigente, solo se reversan las líneas y cantidades que el cajero
    marque.

    Desde el 24/11/2026 lo normal es hacerlo desde Vender («↩ Cambio /
    devolución»), que además deja llevarse otro producto. Esta pantalla
    queda para devolver desde el Historial. Cajero también (decisión de
    Oscar), dentro del plazo; fuera de plazo, solo el gerente."""
    factura = documento_de_empresa(
        FacturaVenta.objects.select_related("cliente").prefetch_related("lineas__producto", "lineas__devoluciones"),
        request,
        pk=factura_id,
    )
    if request.method == "POST":
        lineas = []
        for linea in factura.lineas.all():
            cantidad = request.POST.get(f"cant_{linea.id}", "").strip()
            if cantidad:
                lineas.append({"linea_venta_id": linea.id, "cantidad": cantidad})
        try:
            dev = registrar_devolucion(
                factura=factura, lineas=lineas,
                motivo=request.POST.get("motivo", ""), usuario=request.user,
                tipo_motivo=request.POST.get("tipo_motivo") or "OTR",
                permitir_fuera_de_plazo=es_gerente(request.user),
            )
            messages.success(
                request,
                f"Devolución {dev.numero} registrada por ₡{dev.total:.0f} sobre la venta {factura.numero}."
            )
            return redirect("core:actividad" if es_gerente(request.user) else "ventas:historial")
        except ValidationError as e:
            messages.error(request, " ".join(e.messages))

    filas = []
    for linea in factura.lineas.all():
        ya_devuelta = sum((d.cantidad for d in linea.devoluciones.all()), 0)
        disponible = linea.cantidad - ya_devuelta
        filas.append({
            "linea": linea,
            "ya_devuelta": ya_devuelta,
            "disponible": disponible,
        })
    from .devoluciones import PLAZO_CAMBIOS_DIAS, dias_desde
    from .models import DevolucionVenta
    return render(request, "ventas/devolver.html", {
        "factura": factura, "filas": filas, "motivos": DevolucionVenta.TipoMotivo.choices,
        "dias": dias_desde(factura), "plazo": PLAZO_CAMBIOS_DIAS,
        "fuera_de_plazo": dias_desde(factura) > PLAZO_CAMBIOS_DIAS, "es_gerente": es_gerente(request.user),
    })


@rol_requerido(CAJERO, GERENTE)
def estado_cuenta(request, cliente_id):
    cliente = documento_de_empresa(Cliente, request, pk=cliente_id)
    documentos = (
        cliente.cxc.select_related("factura")
        .prefetch_related("abonos")
        .order_by("-id")
    )
    return render(request, "ventas/estado_cuenta.html", {
        "cliente": cliente,
        "documentos": documentos,
    })


@rol_requerido(CAJERO, GERENTE)
def historial_compras(request, cliente_id):
    """Todas las compras del cliente (contado y crédito), a diferencia de
    `estado_cuenta` que solo muestra los documentos de CxC (venta a
    crédito). Bloque 1, 2026-08-28: no existía una vista con el historial
    completo — `Cliente.compras` (FacturaVenta.cliente, related_name
    "compras") ya traía el dato, solo faltaba la pantalla."""
    cliente = documento_de_empresa(Cliente, request, pk=cliente_id)
    # Se muestran también las anuladas (marcadas con su insignia): un
    # historial que las esconde no es un historial completo, y el resto del
    # sistema (facturas, devoluciones) sigue el mismo criterio de dejar todo
    # a la vista en vez de ocultarlo.
    facturas = (
        cliente.compras
        .prefetch_related("lineas__producto")
        .order_by("-creado_en")
    )
    return render(request, "ventas/historial_compras.html", {
        "cliente": cliente,
        "facturas": facturas,
    })


@rol_requerido(CAJERO, GERENTE)
@require_POST
def abonar(request, documento_id):
    # DocumentoCxC no tiene FK directa a empresa: se alcanza vía el cliente.
    documento = documento_de_empresa(
        DocumentoCxC, request, campo_empresa="cliente__empresa", pk=documento_id
    )
    try:
        registrar_abono(
            documento=documento,
            monto=request.POST.get("monto", "0"),
            medio=request.POST.get("medio", "EFE"),
            referencia=request.POST.get("referencia", ""),
            usuario=request.user,
        )
        messages.success(request, f"Abono registrado a {documento.factura.numero}.")
    except (ValidationError, ValueError) as e:
        msg = " ".join(e.messages) if isinstance(e, ValidationError) else "Monto inválido."
        messages.error(request, msg)
    return redirect("ventas:estado_cuenta", cliente_id=documento.cliente_id)
