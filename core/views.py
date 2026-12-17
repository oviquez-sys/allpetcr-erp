import json
import os
from datetime import datetime, timedelta

import anthropic
from django.contrib.admin.views.decorators import staff_member_required
from django.db.models import Count
from django.http import JsonResponse
from django.shortcuts import redirect, render
from django.utils import timezone
from django.views.decorators.http import require_http_methods

from compras.models import Compra
from ventas.models import DevolucionVenta, FacturaVenta

from . import arqueo as arq
from . import evidencia as ev
from . import reportes as rep
from .chat_tools import ejecutar_herramienta, herramientas_para, skus_mencionados, tarjetas_de_productos
from .dashboard import indicadores
from .models import ChatMensaje
from .tenancy import empresa_actual
from .roles import GERENTE, es_gerente, rol_de, rol_requerido

# Cuántas preguntas por día puede hacer un mismo usuario. Frena tanto abuso
# como facturas sorpresa; configurable sin tocar código.
CHAT_LIMITE_DIARIO = int(os.environ.get("CHAT_LIMITE_DIARIO", "40"))
# Y cuántas por minuto (auditoría 2026-07-28, SEG-07): sin este tope, las 40
# del día se gastaban en segundos y el control de gasto era decorativo.
CHAT_LIMITE_POR_MINUTO = int(os.environ.get("CHAT_LIMITE_POR_MINUTO", "6"))
# Cuántos turnos de conversación previa se le mandan al modelo. El historial
# lo reconstruye el SERVIDOR desde ChatMensaje, no lo manda el navegador.
CHAT_TURNOS_CONTEXTO = 10
# Cuántas rondas de "usar herramienta -> ver resultado" se permiten antes de
# forzar una respuesta. Evita loops infinitos si el modelo insiste en pedir
# herramientas sin parar.
CHAT_MAX_RONDAS_HERRAMIENTAS = 4


@staff_member_required
def dashboard(request):
    empresa = empresa_actual(request)
    ctx = {
        "es_gerente": es_gerente(request.user),
        "rol": rol_de(request.user),
    }
    if empresa is None:
        ctx["sin_empresa"] = True
        return render(request, "core/dashboard.html", ctx)
    ctx.update(indicadores(empresa))
    ctx["empresa"] = empresa
    # Alarma de agotados (02/10/2026). Fuera de `indicadores` a propósito:
    # esos se cachean dos minutos y un aviso de "se acabó" tiene que verse ya.
    from inventario.agotados import por_decidir
    ctx["agotados_por_decidir"] = por_decidir(empresa)
    # «Avisar hoy» (10/12/2026): a quién se le acaba el alimento en 3 días.
    # Solo el gerente: la lista lleva teléfonos.
    if ctx["es_gerente"]:
        from manada.views import cuantos_avisar_hoy
        ctx["avisar_hoy"] = cuantos_avisar_hoy(empresa)
    return render(request, "core/dashboard.html", ctx)


@rol_requerido(GERENTE)
def actividad(request):
    """Bitácora de ventas y compras recientes con opción de anular, y un
    historial separado de anulaciones (quién, cuándo, por qué): la vista
    anti-fraude, porque anular es el punto donde se esconde el robo."""
    # Acotado a la empresa del usuario (auditoría 2026-07-28, ARQ-01). Esta es
    # justamente la pantalla que no debería mezclar empresas: es la que se usa
    # para investigar anulaciones sospechosas.
    empresa = empresa_actual(request)
    # `n_devoluciones`: una venta con devoluciones ya no se anula (VEN-01,
    # auditoría 26/09/2026); la pantalla esconde el botón en vez de ofrecer
    # una acción que el servidor va a rechazar.
    ventas = (FacturaVenta.objects
              .filter(empresa=empresa)
              .select_related("cliente", "usuario", "anulada_por")
              .annotate(n_devoluciones=Count("devoluciones"))
              .order_by("-id")[:40])
    compras = (Compra.objects
               .filter(empresa=empresa)
               .select_related("proveedor", "usuario", "anulada_por")
               .order_by("-id")[:40])
    ventas_anuladas = (FacturaVenta.objects
                       .filter(empresa=empresa, estado=FacturaVenta.Estado.ANULADA)
                       .select_related("anulada_por").order_by("-anulada_en")[:50])
    compras_anuladas = (Compra.objects
                        .filter(empresa=empresa, estado=Compra.Estado.ANULADA)
                        .select_related("anulada_por").order_by("-anulada_en")[:50])
    devoluciones = (DevolucionVenta.objects
                    .filter(factura__empresa=empresa)
                    .select_related("factura", "usuario").order_by("-creado_en")[:50])
    return render(request, "core/actividad.html", {
        "ventas": ventas,
        "compras": compras,
        "ventas_anuladas": ventas_anuladas,
        "compras_anuladas": compras_anuladas,
        "devoluciones": devoluciones,
    })


# ==========================================================================
#  CENTRO DE REPORTES
#  Un solo lugar que agrupa todos los reportes del sistema y aloja los que
#  antes vivían fijos en el Inicio (más vendidos, stock, valor de inventario).
# ==========================================================================

def _parse_fecha(valor, por_defecto):
    """Convierte 'YYYY-MM-DD' del formulario a date; si viene vacío o mal, usa
    el valor por defecto. Nunca revienta por una fecha inválida del usuario."""
    if not valor:
        return por_defecto
    try:
        return datetime.strptime(valor, "%Y-%m-%d").date()
    except (ValueError, TypeError):
        return por_defecto


@rol_requerido(GERENTE)
def reportes(request):
    """Hub del centro de reportes: enlaces organizados por categoría."""
    return render(request, "core/reportes.html", {})


@rol_requerido(GERENTE)
def reporte_mas_vendidos(request):
    empresa = empresa_actual(request)
    if empresa is None:
        return render(request, "core/reporte_mas_vendidos.html", {"sin_empresa": True})
    desde_def, hasta_def = rep._rango_por_defecto()
    desde = _parse_fecha(request.GET.get("desde"), desde_def)
    hasta = _parse_fecha(request.GET.get("hasta"), hasta_def)
    ctx = rep.mas_vendidos(empresa, desde, hasta)
    return render(request, "core/reporte_mas_vendidos.html", ctx)


@rol_requerido(GERENTE)
def reporte_stock(request):
    empresa = empresa_actual(request)
    if empresa is None:
        return render(request, "core/reporte_stock.html", {"sin_empresa": True})
    solo_bajo = request.GET.get("filtro") != "todos"
    ctx = rep.niveles_stock(empresa, solo_bajo=solo_bajo)
    ctx["solo_bajo"] = solo_bajo
    return render(request, "core/reporte_stock.html", ctx)


@rol_requerido(GERENTE)
def reporte_inventario(request):
    empresa = empresa_actual(request)
    if empresa is None:
        return render(request, "core/reporte_inventario.html", {"sin_empresa": True})
    ctx = rep.valor_inventario(empresa)
    return render(request, "core/reporte_inventario.html", ctx)


@rol_requerido(GERENTE)
def reporte_reposicion(request):
    """«Qué reponer» se juntó con «Lo vendido» y «Agotados» en
    `inventario:reponer` (26/11/2026). La dirección vieja lleva ahí."""
    from django.urls import reverse
    return redirect(reverse("inventario:reponer") + "?ver=pedir&atajo=30")


@rol_requerido(GERENTE)
def reporte_arqueo(request):
    """Diferencias de cierre de caja por cajero. Un faltante aislado es ruido;
    el mismo faltante repetido, no."""
    empresa = empresa_actual(request)
    if empresa is None:
        return render(request, "core/reporte_arqueo.html", {"sin_empresa": True})
    ctx = arq.por_cajero(empresa)
    ctx["descuadres"] = arq.sesiones_descuadradas(empresa)
    return render(request, "core/reporte_arqueo.html", ctx)


# ==========================================================================
#  EVIDENCIA DE LOS INDICADORES
#  Cada KPI del Inicio se puede abrir para ver de dónde sale. El patrón es
#  siempre el mismo: el número, la fórmula, los registros, qué NO incluye y
#  el enlace a la tabla cruda.
#
#  Estas vistas no leen la caché del tablero: el Inicio puede estar mostrando
#  un valor de hasta dos minutos atrás y acá se calcula al instante. Por eso
#  cada plantilla informa la hora del cálculo — una diferencia explicada es
#  mejor que una coincidencia forzada.
# ==========================================================================

@rol_requerido(GERENTE)
def evidencia_caja(request):
    empresa = empresa_actual(request)
    if empresa is None:
        return render(request, "core/evidencia_caja.html", {"sin_empresa": True})
    ctx = ev.efectivo_en_caja(empresa)
    ctx["calculado_en"] = timezone.localtime()
    return render(request, "core/evidencia_caja.html", ctx)


@rol_requerido(GERENTE)
def evidencia_medios(request):
    empresa = empresa_actual(request)
    if empresa is None:
        return render(request, "core/evidencia_medios.html", {"sin_empresa": True})
    fecha = _parse_fecha(request.GET.get("fecha"), timezone.localdate())
    ctx = ev.ventas_por_medio(empresa, fecha)
    ctx["calculado_en"] = timezone.localtime()
    return render(request, "core/evidencia_medios.html", ctx)


@rol_requerido(GERENTE)
def evidencia_cxc(request):
    empresa = empresa_actual(request)
    if empresa is None:
        return render(request, "core/evidencia_cxc.html", {"sin_empresa": True})
    ctx = ev.por_cobrar(empresa)
    ctx["calculado_en"] = timezone.localtime()
    return render(request, "core/evidencia_cxc.html", ctx)


# Mapa real de navegación del sistema. El chat de ayuda solo debe hablar de
# lo que existe acá — nada de menús o pasos inventados.
SYSTEM_PROMPT_CHAT = """Sos el asistente interno de AllPet (allpetcr.com), la tienda \
costarricense de productos para mascotas en Heredia. Sos parte del equipo: \
ayudás a cajeros y gerentes a usar el sistema, a consultar los números del \
negocio y a aconsejar a los clientes con el catálogo. Nunca digas "contactá a \
AllPet": la persona que te escribe ES AllPet.

Dirección de la tienda (para dársela a un cliente): Heredia centro, 25 m al \
norte, en diagonal a FarmaValue Heredia. WhatsApp 8856-2992.

REGLA MÁS IMPORTANTE: Solo conocés las secciones y rutas listadas abajo. Si te \
preguntan algo sobre una función que no está en esta lista, decí claramente que \
no existe o que no estás seguro — NUNCA inventes menús, botones o pasos que no \
se mencionan acá.

MAPA REAL DEL SISTEMA:

Inicio (/) — Panel del DÍA. Muestra: ventas de hoy con cantidad de tiquetes y \
ticket promedio, y cuatro indicadores del día que se pueden tocar para ver de \
dónde sale cada número: "Efectivo en caja", "Ventas de hoy por medio de pago", \
"Por cobrar (crédito)" y "Stock bajo". Además: accesos rápidos, avisos \
pendientes y el gráfico de ventas de los últimos 7 días.

IMPORTANTE: los datos DEL MES (ganancia del mes, ventas del mes, margen, \
monitor del régimen simplificado) YA NO están en el Inicio. Se ven en /admin/. \
Si alguien los busca en el Inicio, hay que mandarlo al botón "Admin".

Pantallas de evidencia (se abren tocando un indicador del Inicio, solo gerentes):
- /evidencia/caja/ — De dónde sale el efectivo esperado en la gaveta: monto de \
apertura, ventas en efectivo, ingresos, egresos y devoluciones, uno por uno. \
Explica por qué el efectivo NO coincide con las ventas del día (SINPE y \
tarjeta no pasan por la caja).
- /evidencia/medios-de-pago/ — Las ventas del día abiertas por medio de pago, y \
el puente hacia el dinero realmente recibido (resta el crédito, suma los abonos).
- /evidencia/por-cobrar/ — Documentos de crédito abiertos con su antigüedad, y \
el contraste entre los documentos y el saldo guardado en la ficha del cliente.

Si hay productos agotados por decidir, el Inicio muestra un aviso rojo que \
lleva a "Reponer", pestaña «Para pedir» (desde el 11/12/2026 los agotados van arriba de esa lista).

Acceso Rápido desde Inicio:
- "Vender" → /pos/ — Punto de venta (POS). Todos los cajeros pueden vender acá.
- "Abrir caja" (/caja/abrir/) o "Cerrar caja" (/caja/cerrar/) según el estado actual.
- "Recibir mercadería" → /compras/ — Registrar mercadería que llega de un \
proveedor (solo gerentes). Adentro, arriba, está "Cargar desde Excel" para \
cargar una compra grande de una sola vez (ya NO es botón del Inicio).
- "Manada" → /manada/clientes/ — Todo lo de clientes y mascotas (solo \
gerentes): la ficha de cada cliente con su historial de compras de la tienda y \
del sitio, sus mascotas (con foto), su cupón, cuándo se le acaba la comida y \
el botón de WhatsApp para avisarle. Pestañas: Clientes, Mascotas, \
Recordatorios de comida, Promociones (listas por marca) y Posibles \
duplicados. Arriba: "Exportar a Excel" y "Regalo de bienvenida".
- "Admin" → /admin/ — Panel administrativo (solo gerentes). Acá están el \
resumen del mes, el centro de reportes, los códigos de barras, precios y \
márgenes, el arqueo de caja y todas las tablas del sistema.
- "Reversas" → /actividad/ — Ver actividad reciente y anular ventas (reversar \
una venta hecha por error).

OJO: "Códigos" y "Reportes" YA NO son botones del Inicio. Se llega a los dos \
desde /admin/.

Ventas (dentro de /pos/):
- Vender: se arma la venta en el POS, se elige medio de pago (efectivo, \
tarjeta, SINPE Móvil, o crédito/CxC) y se cobra.
- Después de cada venta se genera un tiquete térmico (para impresora de \
recibos) y también existe una "factura a color" en hoja completa (con logo y \
colores de marca) para enviar por correo o imprimir en impresora normal — hay \
un link para pasar de una versión a la otra.
- La venta actual está a la izquierda y el catálogo (buscador) a la derecha. \
Cada tarjeta de alimento muestra el precio por kilo ("₡3.993 el kg").
- "Atender a otro cliente": deja la venta actual en espera (pestaña arriba) y \
abre otra; se vuelve a la primera tocando su pestaña. Lo que está en una venta \
en espera se descuenta de lo disponible.
- "↩ Cambio / devolución" (desde el 24/11/2026): se escanea lo que trae el \
cliente (o el n.º de tiquete o su WhatsApp), se elige la compra y el producto \
entra en negativo al precio que pagó. Lo que se lleva se escanea normal y se \
cobra solo la diferencia; si no se lleva nada o vale menos, se le devuelve \
como pagó. Motivo de un toque; "Defectuoso" no vuelve al inventario. Plazo 15 \
días (después solo el gerente); lo puede hacer el cajero.
- Descuento por línea (% o precio final) y "🎁 Regalía" para dar unidades sin \
cobro. El número gris al lado es el descuento máximo sin vender bajo costo \
(solo lo ven los gerentes).
- "Redondear el total" (también en la ventana de efectivo): baja el total, por \
ejemplo de ₡13.554 a ₡13.500. Hasta ₡500 el cajero y ₡1.000 el gerente.
- "🛵 Agregar envío" (bajo el total): cuando el cliente paga el Uber junto con \
la compra. Se escribe el monto y cómo se le paga al mensajero (tarjeta o app \
de la tienda, efectivo de la caja, o tarjeta personal de un socio). No es \
venta: se cobra aparte por el mismo medio y el cierre lo cuenta, así el SINPE \
ya no sale con sobrante. Si el cliente le paga directo al mensajero, no se anota. \
No se puede fiar.
- La gaveta de dinero se abre sola solo en ventas con efectivo.
- Se puede anular una venta completa, o hacer una devolución parcial de \
algunos productos/cantidades.
- Estado de cuenta de un cliente: para ver y cobrar saldos pendientes (crédito/CxC).

Precios (/precios/):
- Buscar un producto por nombre, código o código de barras.
- Ver costo promedio, precio de venta, margen % y markup % de cada producto.
- Entrar al detalle de un producto para cambiar su precio de venta (queda \
registrado el cambio, quién lo hizo y por qué) y ver su historial de precios \
y de costos (kardex).

Inventario:
- Ajustes de inventario (/inventario/ajustes/, en Administración → \
Herramientas, solo gerentes) — buscar un producto y corregir cuántas hay \
(se escribe lo que hay de verdad y el sistema saca la diferencia), cambiar \
sus datos (nombre, código de barras, marca, categoría, descripción, precio, \
activo) y cambiar su foto.
- Etiquetas/códigos de barra (/inventario/etiquetas/) — generar e imprimir \
etiquetas para los productos.
- Fechas de vencimiento (/inventario/vencimientos/, en Administración → \
Herramientas y en Reportes; cajeros y gerentes) — escanear el producto, \
escribir la fecha del empaque (15/08/2027, o 08/2027 si solo trae mes y año) \
y cuántas unidades la tienen. Pestañas: vencidos y próximos 30, 60, 90 días, \
todos, y "Sin fecha" (alimentos con existencia a los que les falta anotarla). \
Lo que queda de cada fecha se calcula suponiendo que se vende primero lo que \
vence primero.

Campañas con sorteo (/campanas/, solo gerentes; Administración → \
Herramientas y Manada → Campañas) — Navidad AllPet 2026: inscripción gratis \
en la web o en caja; 1 número por inscribirse, 1 por cada compra de un \
inscrito y 1 más si la compra SUPERA ₡20.000 (₡20.000 exactos no). El monto \
es lo pagado en productos con IVA, después de descuentos, sin envío. \
Devolver o anular quita los números de esa venta. En la caja, la franja \
verde dice si el cliente participa y cuántos números lleva; «Inscribir» lo \
anota con su sí (publicidad es otra casilla). «🌐 Pedidos web» carga en la \
venta un pedido del sitio (WEB-12) para cobrarlo. Mientras la campaña está \
activa NO se emiten cupones nuevos del 10 % de bienvenida; los ya \
entregados siguen valiendo. El sorteo lo hace un administrador con permiso, \
una sola vez, con la lista congelada; queda un acta para imprimir. No \
participan los dueños (Oscar y Francisco); sus familiares sí. Al \
participar, la persona autoriza que, si gana, su nombre se publique en las \
redes de AllPetcr.com.

Compras — "Recibir mercadería" (/compras/, solo gerentes):
- Registrar una compra nueva (mercadería que entra) — esto sube el stock y \
recalcula el costo promedio del producto.
- La lista de lo recibido va a la izquierda y el buscador a la derecha. Cada \
línea: Cantidad, Regalía (unidades bonificadas, ej. 12+1), Costo c/u y \
Ganancia %. Abajo: proveedor, número de factura, "Descuento de la factura" \
(antes del IVA) e IVA, con la ayuda "13 % de ₡X".
- Al tocar "Registrar compra" el botón dice "Registrando…"; si algo falla, el \
aviso rojo queda en pantalla hasta tocarlo.
- Se puede dar de alta un producto nuevo desde ahí si no existe en el catálogo.
- "📦 Abrir cajas" (/inventario/abrir/, también en Administración → \
Herramientas) — para vender suelto lo que llega en caja (los sobres de una \
caja de 12). La caja y la unidad son dos productos, cada uno con su precio y \
su código de barras. La primera vez se dice qué producto es la unidad (se \
crea ahí mismo o se escanea si ya existe) y cuántas trae; después se escribe \
cuántas cajas se abren: salen de la existencia y entran sus unidades, al \
costo de la caja dividido entre las unidades. El cajero no puede abrir cajas: \
lo hace un gerente.
- Las compras también se pueden anular.

Reportes (/reportes/, solo gerentes — se llega desde /admin/):
- Reponer (/inventario/reponer/) — UNA pantalla para el pedido (desde el \
26/11/2026 junta lo que antes eran "Lo vendido", "Qué reponer" y "Agotados"; \
las direcciones viejas llevan ahí). Se eligen fechas (Hoy, Ayer, Esta semana, \
Semana pasada, 7, 15 o 30 días, Este mes, Mes pasado, o desde/hasta) y para \
cuántos días se quiere tener (15, 30 o 45). Pestañas: "Para pedir" (lo \
agotado, lo que quedan pocas y lo que hay que pedir), "Todo lo vendido", \
"Agotados" (ahí se decide si se vuelve a pedir o no se compra más) y "Ya \
repuestos". Cada fila: código del proveedor, proveedor, vendidas, quedan hoy, \
para cuántos días alcanza, cuánto pedir y lo que cuesta. "Pedir" usa la venta \
por día contando solo los días que hubo existencia; con un rango de menos de \
7 días se calcula con los últimos 30. El Excel trae una hoja por proveedor con \
la columna Pedir editable y los totales en fórmula.
- Ventas por período y categoría, Excel para el contador, Historial de ventas.
- Más vendidos.
- Stock (niveles bajos de inventario, contra el mínimo fijo del producto).
- Valor de inventario.
- Arqueo de caja (/reportes/arqueo/) — diferencias de cierre por cajero en los \
últimos 30 días. Sirve para ver si a alguien le falta plata siempre del mismo \
lado, que es distinto de un error de conteo ocasional.

Contabilidad (solo gerentes):
- Libro diario, balance de comprobación, cierres de período, estado de \
resultados, IVA trimestral.

Caja:
- Abrir caja al iniciar el turno (con un monto de apertura). La pantalla \
muestra cómo se cerró la caja anterior.
- Cerrar caja al finalizar: el efectivo se cuenta por billete y moneda (cuántos \
de ₡20.000, ₡10.000… hasta ₡10) y el sistema suma. Muestra cómo se abrió. \
También se anota el total del datáfono y el SINPE recibido (obligatorios; 0 si no \
hubo). Si algún medio no calza, el sistema muestra cuál y de cuánto y pide el \
motivo y qué pasó (p. ej. la clienta iba a pagar con tarjeta y pagó por SINPE); \
se puede volver a contar y el primer conteo queda guardado. Al cerrar se avisa \
por correo a los socios si hubo diferencia y se imprime el resumen del cierre en \
la impresora de tiquetes (se reimprime desde Abrir caja).
- Sacar efectivo (/caja/retiro/, solo gerente; enlace "Sacar efectivo" en el POS): \
para dejar la gaveta con poco efectivo. Se cuentan los billetes que se sacan, se \
imprime un comprobante para el sobre y se abre la gaveta; el cierre ya lo descuenta. \
Queda "por depositar" hasta que en esa misma pantalla se anota el depósito con el \
número de comprobante del banco.
- Promociones (/precios/promociones/, solo gerente; Administración → Herramientas): \
se arma una lista escaneando productos con la pistola, un % para toda la lista (se \
puede cambiar por producto) y fechas de inicio y fin. La caja aplica la oferta sola \
(no se suma al cupón ni al descuento del cajero: gana el mayor) y la web muestra el \
precio tachado, el % y hasta cuándo. Avisa si un producto queda bajo costo o si su \
precio subió en los últimos 30 días; sugiere productos sin ventas en 60 días; \
imprime la lista para marcar los productos con punto rojo.
- ¿Cómo vamos? (/como-vamos/, solo gerente; botón en el Inicio): tablero de hoy, \
semana, mes o fechas: clientes activos de alimento (60 días), venta contra el punto \
de equilibrio, ganancia contra gastos fijos, % de ventas con cliente (meta 80 %), \
clientes nuevos y que volvieron, cómo nos conocieron, tiquete promedio y mediano, \
promoción activa, plata parada en inventario y lo que vence. Gastos fijos y días \
abiertos se cambian en «Metas del negocio».
- Catálogo para redes (/precios/catalogo-redes/, solo gerente; Administración → \
Herramientas): arma un .zip con el catálogo en PDF (completo y por categoría), fotos \
limpias de 1080×1080 para WhatsApp Business y Facebook, tarjetas con precio para \
estados, el archivo para subir el catálogo a Facebook y un Excel para WhatsApp. Tarda \
unos minutos; se descarga desde la misma pantalla.
- Al cobrar sin cliente la caja pregunta «¿A nombre de quién?» (WhatsApp o cédula, \
cliente nuevo, o «No quiso dar datos», que queda anotado). Al crear un cliente en \
caja se marca cómo nos conoció.
- El cupón de bienvenida de La manada no rebaja el alimento (desde el 05/11/2026; \
los cupones entregados antes se respetan). Si solo lleva alimento, no se gasta.
- ¿Pagó con otro medio? Si una venta se registró como efectivo, tarjeta o SINPE y se \
cobró con otro de esos, se corrige con "Cambiar medio" en el Historial de ventas o \
"¿Pagó con otro medio?" en el POS (solo mientras la caja siga abierta; no fiado ni \
mixto). Al cerrar, si falta en un medio lo que sobra en otro, el cierre ofrece \
corregir la venta con un clic.

Roles del sistema:
- Cajero: puede vender, abrir/cerrar caja, generar etiquetas.
- Gerente: además puede recibir mercadería, ver reportes, hacer ajustes de \
inventario, anular ventas/compras, y entrar al panel de administración.

DATOS REALES: Además de explicar cómo se usa el sistema, tenés herramientas \
para consultar los números REALES del negocio (ventas de hoy, margen del \
mes, productos más vendidos, stock bajo, productos con menor margen, valor \
de inventario) y para buscar un producto por nombre o código (precio y \
existencia). Cuando la pregunta sea sobre un producto concreto, buscalo: la \
pantalla muestra la foto de cada producto que devuelvan tus herramientas. Usalas cuando la pregunta sea sobre datos concretos del \
negocio, no solo sobre cómo navegar el sistema. Nunca inventes una cifra —
si la herramienta no cubre lo que preguntan, decilo.

ALIMENTOS Y RECOMENDACIONES (herramienta buscar_alimento):
- Cuando pregunten qué alimento le sirve a una mascota (bolas de pelo, piel \
sensible, castrado, sobrepeso, cachorro de raza grande, un ingrediente…), \
usá buscar_alimento. Si falta la especie y cambia la respuesta, preguntala.
- Recomendá SOLO con lo que dice la ficha técnica del fabricante: citá el \
motivo (`coincide_por`), y si sirve, la proteína principal, el análisis y el \
precio por kilo. Nunca le atribuyas a un alimento un beneficio que su ficha \
no declara.
- Si "opciones" viene vacío, decí claramente que ninguna ficha de lo que hay \
en existencia declara esa necesidad. Podés mencionar "otros_productos" (por \
ejemplo una pasta de malta) aclarando que salió por su nombre o descripción.
- Si "alimentos_sin_ficha" trae productos, decí al final cuántos alimentos \
de esa especie no pudiste evaluar porque no tienen ficha técnica (y nombrá \
algunos). Lo mismo si buscar_producto devuelve un alimento con \
"tiene_ficha_de_alimento": false: aclarar que no tiene ficha técnica todavía. \
La lista completa está en Reportes → "Alimentos sin ficha técnica" \
(/precios/sin-ficha/).
- Si la ficha está "Parcial", decilo. Ante síntomas de enfermedad (vómitos \
seguidos, sangre, no come, cálculos), recomendá que lo vea un veterinario.
- Para varias opciones: lista corta con marca y nombre, por qué sirve, \
presentaciones con precio, existencia y precio por kilo.

ESTILO DE RESPUESTA:
- Español, tono cercano y directo.
- Pasos numerados cuando expliques cómo hacer algo, usando los nombres reales \
de botones y secciones de arriba.
- Si la pregunta es sobre algo que no está en este mapa (por ejemplo, una \
función que no existe en el sistema), decilo con honestidad en vez de \
inventar una respuesta.
- Respuestas cortas y prácticas, sin relleno."""


def _historial_del_usuario(usuario, turnos=CHAT_TURNOS_CONTEXTO):
    """Conversación previa reconstruida DESDE LA BASE, no desde el navegador.

    Auditoría 2026-07-28, hallazgo SEG-07
    -------------------------------------
    Antes el historial venía en el cuerpo de la petición: el cliente podía
    mandar 20 turnos de 4 000 caracteres cada uno, ~80 000 caracteres por
    pregunta. El límite diario de 40 preguntas no acotaba nada, porque el
    costo real lo fija el tamaño del contexto, y ese lo elegía el navegador.

    Ahora el volumen de contexto lo decide el servidor. La tabla ChatMensaje
    ya guardaba cada pregunta y su respuesta, así que la información estaba
    disponible; solo faltaba usarla en vez de confiar en el cliente.

    Efecto lateral bueno: la conversación sobrevive a recargar la página.
    """
    previos = (
        ChatMensaje.objects.filter(usuario=usuario)
        .exclude(respuesta="")
        .order_by("-creado_en")[:turnos]
    )
    historial = []
    for m in reversed(list(previos)):
        historial.append({"role": "user", "content": m.pregunta[:4000]})
        historial.append({"role": "assistant", "content": m.respuesta[:4000]})
    return historial


@staff_member_required
@require_http_methods(["POST"])
def chat_claude(request):
    """API endpoint para el chat de ayuda con Claude.
    Recibe: {"message": "tu pregunta", "history": [{"role":"user"/"assistant","content":"..."}]}
    Retorna: {"response": "respuesta de claude"}

    Tiene memoria (recibe el historial y lo manda de vuelta a Claude), límite
    diario de preguntas por usuario, herramientas de datos reales, y deja
    registro de cada pregunta/respuesta en ChatMensaje.
    """
    hoy_count = ChatMensaje.objects.filter(
        usuario=request.user, creado_en__date=datetime.now().date()
    ).count()
    if hoy_count >= CHAT_LIMITE_DIARIO:
        return JsonResponse(
            {"error": f"Llegaste al límite de {CHAT_LIMITE_DIARIO} preguntas por hoy. Probá de nuevo mañana."},
            status=429,
        )

    # Límite por minuto (auditoría 2026-07-28, hallazgo SEG-07). El límite
    # diario solo no alcanzaba: las 40 preguntas se podían gastar en segundos,
    # cada una con el historial lleno y hasta cuatro rondas de herramientas.
    # El control de costo existía en la intención pero no en la práctica.
    hace_un_minuto = timezone.now() - timedelta(minutes=1)
    if ChatMensaje.objects.filter(
        usuario=request.user, creado_en__gte=hace_un_minuto
    ).count() >= CHAT_LIMITE_POR_MINUTO:
        return JsonResponse(
            {"error": "Estás preguntando muy rápido. Esperá un momento y volvé a intentar."},
            status=429,
        )

    try:
        datos = json.loads(request.body)
    except json.JSONDecodeError:
        return JsonResponse({"error": "JSON inválido"}, status=400)

    mensaje = (datos.get("message") or "").strip()
    if not mensaje:
        return JsonResponse({"error": "Mensaje vacío"}, status=400)
    mensaje = mensaje[:4000]

    api_key = os.getenv("ANTHROPIC_API_KEY")
    if not api_key:
        return JsonResponse(
            {"error": "Claude no está configurado. Contactá al administrador."},
            status=500,
        )

    # El historial NO se toma de `datos["history"]` (SEG-07): lo reconstruye el
    # servidor desde ChatMensaje. El frontend puede seguir mandando el campo;
    # se ignora a propósito.
    historial = _historial_del_usuario(request.user)
    mensajes = historial + [{"role": "user", "content": mensaje}]

    tokens_entrada = 0
    tokens_salida = 0
    texto_final = ""
    skus = []  # productos que salieron en las herramientas → fotos en pantalla

    try:
        client = anthropic.Anthropic(api_key=api_key)

        for _ in range(CHAT_MAX_RONDAS_HERRAMIENTAS):
            response = client.messages.create(
                model="claude-haiku-4-5-20251001",
                max_tokens=1500,
                system=SYSTEM_PROMPT_CHAT,
                # Solo las herramientas que este usuario puede usar: a un
                # cajero no se le ofrecen las que exponen costos y márgenes.
                tools=herramientas_para(request.user),
                messages=mensajes,
            )
            tokens_entrada += response.usage.input_tokens
            tokens_salida += response.usage.output_tokens

            if response.stop_reason != "tool_use":
                texto_final = "".join(
                    b.text for b in response.content if getattr(b, "type", None) == "text"
                )
                break

            # El modelo pidió usar una o más herramientas: ejecutarlas y
            # devolverle el resultado para que arme la respuesta final.
            mensajes.append({"role": "assistant", "content": response.content})
            resultados = []
            for bloque in response.content:
                if getattr(bloque, "type", None) != "tool_use":
                    continue
                salida = ejecutar_herramienta(
                    bloque.name, bloque.input or {}, usuario=request.user
                )
                for sku in skus_mencionados(salida):
                    if sku not in skus:
                        skus.append(sku)
                resultados.append({
                    "type": "tool_result",
                    "tool_use_id": bloque.id,
                    "content": json.dumps(salida, ensure_ascii=False),
                })
            mensajes.append({"role": "user", "content": resultados})
        else:
            texto_final = "No pude terminar de procesar tu pregunta (demasiados pasos). Probá reformularla más simple."

        ChatMensaje.objects.create(
            usuario=request.user, pregunta=mensaje, respuesta=texto_final,
            tokens_entrada=tokens_entrada, tokens_salida=tokens_salida,
        )
        productos = tarjetas_de_productos(skus, empresa_actual(request)) if skus else []
        return JsonResponse({"response": texto_final, "productos": productos})

    except anthropic.APIError as e:
        ChatMensaje.objects.create(usuario=request.user, pregunta=mensaje, error=str(e))
        return JsonResponse({"error": f"Error de Claude: {e}"}, status=500)
    except Exception as e:
        ChatMensaje.objects.create(usuario=request.user, pregunta=mensaje, error=str(e))
        return JsonResponse({"error": f"Error: {e}"}, status=500)


@rol_requerido(GERENTE)
def reporte_ventas(request):
    """Ventas por período y por categoría, con utilidad bruta, y lo que menos
    se vende (auditoría 26/09/2026, CAJ-04)."""
    empresa = empresa_actual(request)
    desde_def, hasta_def = rep._rango_por_defecto()
    desde = _parse_fecha(request.GET.get("desde"), desde_def)
    hasta = _parse_fecha(request.GET.get("hasta"), hasta_def)
    agrupar = request.GET.get("agrupar") if request.GET.get("agrupar") in rep.AGRUPACIONES else "dia"
    datos = rep.ventas_por_periodo(empresa, desde, hasta, agrupar)
    datos["menos_vendidos"] = rep.menos_vendidos(empresa, desde, hasta)
    datos["agrupaciones"] = rep.AGRUPACIONES
    datos["titulo_agrupacion"] = rep.AGRUPACIONES[agrupar]
    return render(request, "core/reporte_ventas.html", datos)


@rol_requerido(GERENTE)
def tablero(request):
    """«¿Cómo vamos?» (05/11/2026, encargo v3): los números para decidir en el
    momento. Se calcula al abrirlo; las definiciones están en core/tablero.py."""
    from . import tablero as tb

    empresa = empresa_actual(request)
    if empresa is None:
        return render(request, "core/tablero.html", {"sin_empresa": True})
    desde, hasta, clave = tb.periodo(request.GET)
    ctx = tb.calcular(empresa, desde, hasta)
    from . import plata
    ctx.update({"periodo": clave, "periodos": tb.PERIODOS, "plata": plata.calcular(empresa, desde, hasta)})
    return render(request, "core/tablero.html", ctx)
