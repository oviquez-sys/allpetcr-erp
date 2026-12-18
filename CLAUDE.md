# ALLPETCR ERP — contexto del proyecto

> **Este archivo lo lee Claude automáticamente al abrir la carpeta.** Su
> propósito es que una sesión nueva arranque con el contexto correcto sin que
> Oscar tenga que repetirlo ni buscar archivos.

## Antes de proponer cualquier trabajo: leé `HALLAZGOS.md`

**`HALLAZGOS.md` es la fuente de verdad sobre qué está corregido y qué no.**
No los informes de auditoría: esos se escriben una vez y el código sigue
cambiando.

Esto ya pasó dos veces. El 28/07 se perdió tiempo revisando la auditoría del
22/07 cuyos hallazgos ya estaban cerrados, y horas después volvió a pasar con
la auditoría del 28/07: cuatro de sus siete hallazgos críticos se habían
corregido entre que se escribió el informe (10:14) y que se leyó.

**Regla: verificá el estado real en el código antes de "corregir" algo.**
Y al cerrar un hallazgo, actualizá `HALLAZGOS.md` en el mismo commit.

## Auditoría del 26/09/2026 (rama `auditoria-erp-fase2`)

Informe: `AUDITORIA_ERP_FASE2.md` (sección 0 = qué se hizo y qué le toca a Oscar).
Todo el trabajo está en la rama `auditoria-erp-fase2`, **sin publicar** hasta que
Oscar corra `PUBLICAR_AUDITORIA.bat`. 702 pruebas en verde.

- **El repositorio de GitHub es PÚBLICO.** Nunca subir respaldos, `.dump`, `.sql`,
  Excel con costos ni bases de datos (`.gitignore` ya los bloquea). Pendiente de Oscar:
  ponerlo privado, cambiar contraseñas y regenerar el token de la API.
- Pantallas nuevas: `ventas:historial`, `compras:carga_masiva`, `core:reporte_ventas`,
  `contabilidad:exportar`, `contabilidad:preparacion_fe`.
- Pago mixto: el reparto por medio vive SOLO en `ventas/pagos.py`; ningún reporte
  debe agrupar por `FacturaVenta.medio_pago` por su cuenta.
- Caja compartida por defecto (`CAJA_COMPARTIDA`): `caja.services.sesion_abierta_de`
  devuelve la caja abierta aunque la haya abierto otro usuario.
- Comentarios de plantilla de varias líneas: `{% comment %}`, nunca `{# #}`
  (`core/test_arquitectura.ComentariosDePlantilla`).
- **No correr dos `manage.py test` a la vez**: comparten la base `test_allpetcr` y
  uno le borra la base al otro (pasó el 26/09).

## Qué es

ERP interno de AllPetCR, tienda de mascotas en Heredia Central, Costa Rica.
Django 5.2 sobre PostgreSQL. Lo usa el personal de la tienda: punto de venta,
inventario con kardex, caja, ventas, cuentas por cobrar, compras y
contabilidad de partida doble. Además: `pedidos` (pedidos web, reservas de
stock, avisos de disponibilidad), `api` (API REST para el sitio, Django
REST Framework) y `facturacion_electronica` (modelos y flujo v4.4,
apagados hasta que el negocio pase a régimen tradicional — ver abajo).

Hay un **segundo repositorio**, `allpetcr-web` (Next.js 16), que es el sitio
público. El ERP expone una API real (`api/`, desde el 29/08/2026) que el
sitio ya consume en desarrollo; el puente viejo por JSON
(`exportar_catalogo_web`) sigue existiendo como respaldo cuando el ERP no
es alcanzable. Si un hallazgo dice "del sitio web", no es de este repo.

## Estado (29/08/2026)

- **435 pruebas** en verde · `check --deploy` sin advertencias (modo producción)
- **PostgreSQL** (base `allpetcr` en localhost) desde el 28/07/2026
- 532 productos reales en catálogo, con foto, descripción y taxonomía de
  dos niveles — ya aplicado, ya no es "pendiente"
- Régimen fiscal real: **tradicional desde el primer día** (lo confirmó el
  contador el 18-20/09/2026; hasta entonces se creía RTS). Todo lo que vende
  la tienda lleva IVA 13 %. Márgenes y ganancia ya se calculan sin IVA
  (20/09/2026). El IVA de compras (acreditable) y el resumen mensual de
  IVA están hechos; falta la factura electrónica — ver la sección del
  20/09/2026 en `HALLAZGOS.md`.
- Repos en GitHub: `oviquez-sys/allpetcr-erp` y `oviquez-sys/allpetcr-web`
  (este último recuperado de una corrupción de git el 29/08/2026 — ver
  `REPORTE-NOCHE.md`)

## Cómo correrlo

```
acceso-directo/Iniciar_AllPetCR_ERP.bat     # arranca en el puerto 8000
```

Requiere `POSTGRES_HOST` definido; el `.bat` aborta con instrucciones si falta.

**Las pruebas tardan ~90 s en total.** Corrolas en dos grupos para no chocar
con límites de tiempo:

```
python manage.py test core catalogo inventario pedidos api facturacion_electronica
python manage.py test ventas caja compras contabilidad
```

## Cómo correr comandos en la máquina de Oscar (01/09/2026)

Oscar **no es programador**: es administrador de empresas. Hay que hablarle sin
jerga, decidir lo técnico por él y consultarle solo lo del negocio.

Claude puede **leer y escribir** archivos en su computadora, pero **no puede
ejecutar comandos**: el uso de computadora solo concede las terminales en modo
"clic" —se ven, no se puede teclear en ellas—. Se comprobó el 01/09/2026, no
hace falta volver a intentarlo.

El patrón que sí funciona, y que le deja a Oscar un solo doble clic:

1. Escribirle un `.bat` en la carpeta del ERP que corra lo que haga falta y
   redirija **toda** la salida (`>> "%LOG%" 2>&1`) a un `.txt`.
2. Pedirle que le dé doble clic y avise.
3. Leer el `.txt` desde la carpeta.

Ya existen dos, reutilizables: `CORRER_PRUEBAS.bat` (migración + pruebas) y
`VERIFICAR.bat` (estado de la base real, solo lectura).

Los comandos que se le pasen a mano van **con la ruta completa**, listos para
pegar en PowerShell, y usando `.\.venv\Scripts\python.exe` en vez de activar
el entorno (así PowerShell no pide cambiar permisos de scripts):

    cd "C:\Users\Usuario\Desktop\GRUPO VAYRU\AllPet\CLAUDE\allpetcr-erp"
    .\.venv\Scripts\python.exe manage.py test compras

**Ojo**: que las pruebas pasen NO prueba que la base real esté migrada —las
pruebas arman su propia base temporal—. Para la base real, `VERIFICAR.bat`.

## Impresoras de la tienda (05/09/2026)

Tres aparatos, y solo dos necesitan código:

| Aparato | Nombre en Windows | Cómo lo usa el ERP |
|---|---|---|
| Etiquetas Xprinter XP-360B (rollo 44,5 × 31,8 mm) | `Xprinter XP-360B` | imagen dibujada con Pillow, enviada **por el driver** |
| Recibos Caysn/Cashino 80 mm | `Caysn 80mm` | ESC/POS **crudo**, corta el papel solo |
| Pistola lectora (USB HJ Scanner) | — | es un teclado; el POS y "Recibir mercadería" ya la aprovechan |
| Gaveta de dinero Dynapos (cable RJ11) | — | va al puerto **DK de la Caysn**, no a la computadora; la abre el pulso `ESC p` |

**Diseño de la etiqueta (09/09/2026).** De arriba abajo: logo AllPetcr.com,
precio en grande, código de barras con su número, descripción corta. Lo eligió
Oscar copiando la etiqueta de fábrica de un proveedor. El reparto vertical es a
mano en `impresion/etiqueta.py` con alturas fijas en milímetros, para que todas
las etiquetas del rollo se vean iguales; la prueba
`test_nada_se_sale_de_la_etiqueta` es la que evita que un cambio de tamaño de
letra empuje la descripción fuera del papel. El logotipo vive ya binarizado en
`impresion/marca/` (la térmica solo imprime negro o nada) y si falta el archivo
la etiqueta sale sin logo en vez de reventar.

**El logo va en los dos.** Vive ya binarizado en `impresion/marca/` y lo carga
`impresion/logotipo.py`, que es el único lugar donde se compone: la etiqueta lo
dibuja dentro de la imagen y el tiquete lo manda como imagen de trama ESC/POS
(`GS v 0`, ver `tiquete.bytes_logo`). Está en un módulo aparte justamente para
que no se separen y un día el logo del recibo deje de ser el de la etiqueta. En
el tiquete se rellena con blanco hasta el ancho del papel en vez de usar
`ESC a 1`, porque no todos los firmwares centran las imágenes. Con
`TIQUETE_LOGO_PUNTOS=0` el recibo vuelve a salir sin logo.

**Gaveta de dinero (19/10/2026).** Pedido de Oscar: que se abra sola con las
ventas en efectivo. Es un electroimán enchufado al puerto DK de la térmica:
Windows no la ve, se prueba con `PROBAR_GAVETA.bat`. El POS antepone
`tiquete.ABRIR_GAVETA` (patillas 2 y 5: no se anotó con cuál abrió) al tiquete
de una venta NUEVA con efectivo o mixta con parte en efectivo
(`ventas.views._entra_efectivo`); la reimpresión y la venta repetida no la
abren. Viaja dentro del mismo trabajo del agente: no hay que rearmar el .exe.
`GAVETA_AUTOMATICA=0` la apaga. Pruebas: `impresion/test_gaveta.py`.

**No volver a intentar comandos crudos con la XP-360B.** El 05/09/2026 se le
mandaron TSPL, ZPL y EPL: no imprimió ninguno. Por el driver imprime perfecto.
La térmica de recibos es al revés: ESC/POS crudo es lo correcto ahí.

Todo vive en `impresion/`, y es el único módulo que habla con Windows
(`impresion/windows.py`). Está aislado a propósito: el día que el ERP se mude
al VPS, el servidor deja de ver el USB de la tienda y habrá que poner un
agente en la caja — ese día se reemplaza ese archivo y nada más.

- `INSTALAR_IMPRESION.bat` — instala pywin32 y Pillow, corre las pruebas y deja
  el diagnóstico en `resultado_impresion.txt`.
- `PROBAR_IMPRESORAS.bat` — saca una prueba en papel de cada impresora.
- `/impresion/estado/` — la misma comprobación desde el navegador (gerente).

## El agente de impresión (10-12/09/2026)

Ese día llegó: el ERP corre en DigitalOcean y el servidor de Nueva York no ve
el USB del mostrador. El ERP ya no imprime: **encola**. `_agente_impresion.py`
corre en la tienda, le pregunta al ERP cada 3 segundos si hay algo y lo manda a
la impresora que tiene al lado.

- El agente pregunta hacia afuera; nadie le abre un puerto a la tienda.
- Es tonto a propósito: recibe bytes y los entrega. El diseño del tiquete y de
  la etiqueta se arma en el servidor, así que cambiarlos no obliga a
  actualizar nada en la tienda.
- Los trabajos **vencen a los 15 minutos** (`IMPRESION_VIGENCIA_MINUTOS`):
  encender la computadora a mediodía no debe escupir los tiquetes de la mañana.
- Se protege con `IMPRESION_AGENTE_TOKEN` (en `_llaves_agente.py`, que NO se
  sube: el repo es público). Sin la variable, las puertas quedan **cerradas**.

**Hay varias computadoras y unas solas impresoras (12/09/2026).** Oscar tiene
la suya, Francisco la suya y más adelante habrá una de un empleado; las
impresoras viven en el mostrador. Por eso el agente manda en cada consulta la
lista de impresoras que esa máquina tiene instaladas y el ERP solo le entrega
los trabajos que puede imprimir de verdad (`cola.tomar_pendientes`). Sin ese
filtro, el agente que Oscar dejó abierto en la casa se llevaba el tiquete de
una venta hecha en la tienda, fallaba, y el cliente se quedaba sin comprobante
sin que nadie entendiera por qué. Con el filtro, el agente se puede instalar en
las tres computadoras sin pensarlo: cada una se lleva solo lo suyo.

Cuidado con un detalle: en esa función `impresoras=[]` (máquina sin ninguna
impresora) tiene que dar cero trabajos y `impresoras=None` (no se mandó la
lista) tiene que darlos todos. Confundirlos revive el problema entero.

**Conectadas, no instaladas (06/10/2026).** En la tienda se usan dos
computadoras en horarios distintos y el cable de las impresoras pasa de una a
otra. Windows deja las colas listadas aunque el cable esté en la otra máquina,
así que la que no lo tenía se llevaba el trabajo y mostraba un error. Ahora el
agente manda `windows.impresoras_conectadas()` (descarta colas «sin conexión»:
atributo 0x400 o estado offline/no disponible; una copia «(Copiar N)» viva
cuenta como la original). Y si igual le toca un trabajo y la impresora no está
(`ImpresoraNoDisponible`), lo devuelve: `resultado` con `devolver=True` →
`cola.reportar` lo pasa a PENDIENTE sin aviso en pantalla. Los agentes viejos
no mandan `devolver` y siguen igual hasta reinstalarlos. Requiere rearmar el
.exe. Pruebas en `impresion/test_dos_computadoras.py`.

- `AGENTE_IMPRESION.bat` — la forma vieja (ventana abierta todo el día). Queda
  solo para diagnosticar a mano.

**Programa instalable, sin .bat (27/09/2026).** `AllPetCR-Impresion.exe`
(PyInstaller, un solo archivo, lleva Python, el agente y la llave). Doble clic
en cualquier computadora con impresoras → se instala en
`%LOCALAPPDATA%\AllPetCR\Impresion`, sin pedir administrador, arranca con
Windows (entrada `Run` de HKCU) y una tarea programada lo relanza cada 10 min
(un mutex evita copias dobles). Corre sin ventana con el logo junto al reloj
(verde conectado / naranja sin conexión) y notifica si un trabajo falla.
Volver a abrir el instalador = actualizar; `--desinstalar` o el menú del icono
lo quitan.

- Código: `_agente_escritorio.py` (instalar, bandeja, arranque) sobre el motor
  `_agente_impresion.py`. Se arma con `CONSTRUIR_AGENTE_IMPRESION.bat` y queda
  en `AllPet\INSTALADORES`, **fuera del repo**: lleva la llave adentro.
- Rearmarlo solo si cambia la llave, la URL o el código del agente; el tiquete
  y la etiqueta se dibujan en el servidor.
- **Avast** revisa HTTPS con su propio certificado raíz, y Python 3.13 lo
  rechazaba (`VERIFY_X509_STRICT`): el agente quedaba «sin conexión» para
  siempre. `_contexto_tls` apaga solo esa exigencia; cadena y nombre se
  siguen verificando. No «arreglarlo» apagando la verificación entera.
- La tarea se crea desde XML: por defecto Windows no la arranca con batería y
  la mata a las 72 h.

## Respaldos, después de la mudanza al servidor (12/09/2026)

Hasta esta fecha los respaldos los sacaba la computadora de Oscar. Eso dejó de
proteger el negocio el día que el ERP se mudó a DigitalOcean: las ventas pasaron
a ocurrir en la base de la nube, y la tarea de su computadora seguía copiando la
base **local** —la vieja— en verde todos los días. Un respaldo que no falla y no
protege es peor que no tener ninguno: da por cubierto lo que no lo está.

Ahora hay tres capas, y cada una cubre lo que la anterior no:

| Capa | Qué protege | Dónde vive | Cuánto dura |
|---|---|---|---|
| Respaldo automático de DigitalOcean | que se caiga la base | misma cuenta | 7 días |
| `manage.py respaldar` en el servidor, diario | borrado por error, mudanza | bucket Spaces, carpeta `respaldos/` | 30 copias |
| `TRAER_RESPALDOS_NUBE.bat` en la tienda, diario | perder la cuenta de DigitalOcean entera | OneDrive de Oscar | 60 copias |

Detalles que no hay que perder:

- El respaldo del servidor va **sin fotos** (`--sin-fotos`): las fotos ya viven
  en el bucket y pesan 130 MB. Lo que cambia todos los días se respalda todos
  los días; lo que cambia poco, poco.
- El zip sube con permiso **privado**. En ese mismo bucket las fotos de producto
  son públicas; el zip lleva ventas, clientes y contabilidad.
- Si el comando corre en el servidor y no hay a dónde mandar la copia, **falla a
  propósito**. El disco del contenedor se borra en cada despliegue: terminar
  "bien" ahí sería mentir.
- `pg_dump` tiene que ser de PostgreSQL **18**, igual que el servidor de base.
  Por eso el Dockerfile agrega el repositorio oficial de PostgreSQL; Debian 12
  solo trae la 15 y pg_dump se niega a volcar una base más nueva que él.
- Backblaze B2 sigue siendo el destino preferido (llave "Write Only" + Object
  Lock: ni un administrador puede borrar lo subido). Si esas variables están
  puestas, gana B2 y el bucket no se usa. Falta abrir la cuenta.
- La tarea de la tienda **falla a propósito** si el respaldo más reciente del
  servidor tiene más de 36 horas, y manda un correo. Es la única señal de que
  el trabajo del servidor dejó de correr.

## Documentos del proyecto

| Archivo | Para qué |
|---|---|
| `HALLAZGOS.md` | **Estado de los 42 hallazgos de auditoría. Empezá por acá.** |
| `REPORTE-NOCHE.md` | Sesión del 28-29/08/2026: pedidos, API, facturación electrónica, sitio web conectado al catálogo real. Alertas, decisiones y pendientes de esa noche. |
| `INVENTARIO.md` | Lo que ya existía antes de esa sesión — para no reconstruir lo que ya estaba hecho |
| `README.md` | Historia del desarrollo por sprints |
| `ACTUALIZAR_INVENTARIO.txt` | Cómo sincronizar el Excel con el ERP y el sitio |
| `COMO_USAR.txt` | Manual para el personal de la tienda |
| `PRODUCCION.txt` | Guía de despliegue en VPS |
| `RESPALDOS.txt` | Cómo respaldar y restaurar |
| `../Auditoria_2026-07-28/` | Auditoría integral, 8 documentos (F0–F7) |

## Fotos de producto (20/09/2026)

Regla de Oscar: **donde se hable de un producto, se ve su foto.**

- En plantillas, SIEMPRE `{% foto_producto p 44 "clickable-product-img" %}`
  (tag builtin, `core/templatetags/fotos.py`). En pantallas armadas en
  JavaScript, `fotoHTML(p, tam, clase)` de `static/js/fotos.js`, con los datos
  de `core.imagenes.completar_foto` / `datos_foto`. En el admin,
  `core.admin_fotos.columna_foto("producto")`.
- **Nunca** `{{ MEDIA_URL }}{{ p.imagen }}` ni `/media/...`: en el servidor
  las fotos viven en el bucket y esa URL da 404. Eso dejó fotos rotas en
  Precios, Stock, Devolver y "Registrar entrada" hasta el 20/09.
  `core/test_fotos.py` lo verifica solo.
- Se muestran **miniaturas** (`productos/min/<sku>.webp`, 240 px, ~10 KB),
  no el original de ~1024 px. Se crean al guardar la foto; si falta una, el
  navegador pide `/foto/<id>/`, que la genera y redirige. `entrypoint.sh`
  corre `generar_miniaturas` en segundo plano en cada despliegue.
- El chat de ayuda tiene la herramienta `buscar_producto` y la respuesta trae
  la foto de cada producto que devolvieron las herramientas.

**Solo las fotos nuevas (12/10/2026).** Las carpetas de fotos juntan todas
las compras (la de alimentos oficiales ya tenía 145) y los .bat las volvían a
subir todas. Ahora `CARGAR_FOTOS_ALIMENTOS.bat` y `CARGAR_FOTOS_EDITADAS.bat`
usan `cargar_fotos_por_sku --solo-cambiadas`: se salta la foto cuyo archivo ya
está en el bucket con los mismos bytes (`core.imagenes.ya_guardada_igual`,
compara el ETag/MD5 sin descargar). No se exige que el producto siga
apuntando a ella: si después le pusieron otra foto, fue a propósito y no se le
devuelve la vieja. El de alimentos primero corre `--simular` y le muestra a
Oscar la cuenta real antes de pedirle el SI.

## Búsqueda por descripción (20/09/2026)

Regla de Oscar: los buscadores de producto deben encontrar por **nombre o
descripción**, no solo por nombre. Ejemplo real: "peluche gallina" o "taza
comida azul" — la palabra clave a veces solo está en la descripción, no en
el nombre corto del producto.

- **POS, Recibir mercadería, Etiquetas** (JS con la lista precargada): el
  filtro del navegador ahora también compara contra `descripcion`. Cada
  vista Python que arma esa lista (`ventas.views.pos`, `compras.views.nueva`,
  `inventario.views.etiquetas`) agrega el campo `descripcion` al `.values()`.
- **Precios** (`catalogo.views.precios`): el filtro del servidor agrega
  `Q(descripcion__icontains=q)`.
- **Chat de ayuda** (`buscar_producto` en `core/chat_tools.py`): busca
  palabra por palabra, y cada palabra puede caer en el nombre O en la
  descripción — no exige la frase completa en un único campo, porque
  "azul" puede estar solo en la descripción mientras "taza" y "comida"
  están en el nombre.
- Pendiente, si Oscar lo pide: el buscador del sitio web (`api/views.py`,
  parámetro `?q=`) todavía solo busca en nombre y SKU exacto — no se tocó
  porque alimenta el sitio público (`allpetcr-web`) y no es lo que Oscar
  pidió esta vez.

## CABYS de cada producto (21/09/2026)

- `catalogo/cabys.py` es la ÚNICA tabla de códigos: cada uno verificado en
  la API de Hacienda (`api.hacienda.go.cr/fe/cabys?codigo=`), con su
  descripción oficial. Todos son de 13 %. `test_cabys` falla si una regla
  apunta a un código que no está en la tabla — así no se cuela uno inventado.
- Se asigna por categoría raíz, afinado por palabras del nombre y de la
  subcategoría (champú vs. cepillo, collar antipulgas, alimento húmedo).
- `asignar_cabys` no pisa un código ya puesto (a mano o por el contador)
  salvo `--reemplazar`, y no le pone código a un producto con IVA distinto
  de 13 %. Siempre deja el Excel `data/CABYS_PARA_EL_CONTADOR.xlsx`.
- Se aplica en el servidor con `ASIGNAR_CABYS.bat` (patrón de siempre: pide
  la contraseña, simula, pregunta SI).
- Desde la sandbox de Claude la API de Hacienda solo responde por WebFetch:
  `curl` la bloquea el proxy.

## Fichas de alimento (26/09/2026)

Información oficial de cada FÓRMULA de alimento (no de cada bolsa): beneficios,
"ideal para", análisis garantizado, ingredientes, guía de alimentación y
fuentes con fecha. Modelo `catalogo.FichaAlimento`; cada `Producto` apunta a
la suya por `ficha_alimento`. El sitio la recibe en el detalle de la API.

- Las fichas viven como JSON en `catalogo/fichas_alimento/` (versionadas en
  git) y se pasan a la base con `manage.py cargar_fichas_alimento`
  (`CARGAR_FICHAS_ALIMENTO.bat` para el servidor). Editar la ficha en el admin
  sirve, pero la próxima carga del JSON la pisa: corregir en el JSON.
- Etiquetas (etapas, necesidades, beneficios, nutrientes): vocabulario cerrado
  en `catalogo/alimentos.py`. Una clave nueva va ahí primero.
- Valores del análisis en formato canónico (punto decimal, sin miles).
- Estados: `verificado` y `parcial` se publican; `sin_investigar` y `revisar`, no.
- Regla absoluta: nada se deduce ni se copia de otra fórmula. Si el fabricante
  no lo publica, el campo queda vacío y la sección no se muestra.
- Fichas viejas: filtro "última verificación" en el admin.

## Tope de descuento disfrazado en el POS (02/10/2026)

Pedido de Oscar: al negociar un descuento frente al cliente, saber hasta dónde
ceder sin que se note. En el POS, solo para gerentes, cada tarjeta y cada línea
del carrito llevan dos dígitos gris claro sin rótulo (p. ej. `38`): el descuento
máximo en % sin vender bajo costo = margen sin IVA redondeado hacia abajo (desde
el 25/11/2026 con el costo de reposición si es mayor; ver más abajo). En la
línea del carrito se tiñe rosado si el descuento escrito lo pasa. **Es a
propósito casi invisible y sin explicación: no "mejorarlo" poniéndole rótulo.**
Lógica en `ventas.views._filas_pos(con_tope=...)`; pruebas en
`ventas/test_tope_descuento.py` (incluye que al cajero no le llegue).

## Vender (POS) con la venta en grande (17/10/2026)

Pedido de Oscar: "lo mismo" que en Recibir mercadería. La venta a la
IZQUIERDA y en grande; el catálogo a la derecha, angosto (`minmax(330px,31%)`).
- Cada producto en UNA fila (foto+nombre+precio c/u · − n + · Regalía /
  Descuento % / o precio ₡ / tope · monto). `@container (max-width:900px)` baja
  los controles a un 2.º renglón (pasa en laptop 1366); `(max-width:520px)` en
  celular pone el nombre arriba con todo el ancho.
- Arriba: cliente y casilla dorada lado a lado. Abajo (`.pie`): a la izquierda
  el resumen de la última venta (`#ultima`) y la nota; a la derecha total,
  Efectivo/Tarjeta/SINPE/Mixto y Fiado. Con alto ≤ 820 px el pie se compacta.
- Lo recién escaneado se lleva a la vista y parpadea (`resaltarLinea`).
- El botón de la línea dice "🎁 Regalía" (antes "Regalo"); el tiquete impreso
  sigue diciendo REGALO, que es lo que lee el cliente.
- El chat sigue oculto y se abre con "Asistente"; ahora cae sobre el catálogo.
- **Ventas en espera** (pedido de Oscar: una clienta fue a buscar más cosas y
  llegó otra a pagar). Botón "Atender a otro cliente" → la venta queda en una
  pestaña (cliente · total · "en espera") y se abre otra. Cada venta guarda
  carrito, cupón, cliente y su `clave` de cobro. `enEspera(id)` resta lo
  apartado en otras ventas del stock disponible. Se guardan en `localStorage`
  (`allpetcr.pos.ventas`, se descartan pasadas 12 h) para sobrevivir un Ctrl+F5.
  El servidor no se enteró: una venta en espera no existe hasta cobrarse.

## Aviso de agotados (02/10/2026)

Pedido de Oscar: cuando un producto que tuvo existencia queda en cero, alarma
visible y una lista (con código del proveedor) para decidir si se vuelve a
pedir. La decisión es del negocio.

- Modelo `inventario.Agotamiento`. Lo abre y lo cierra SOLO
  `registrar_movimiento` (`_avisar_agotamiento`): salida VEN/REG/AJU/TRA que
  deja stock 0 → abre; cualquier entrada → cierra (`repuesto_en`). La
  anulación de una compra (DEV negativo) no avisa. Uno abierto por producto
  (restricción en la base).
- Lista: pestaña «Agotados» de `inventario:reponer` (26/11). Código del proveedor = SKU sin BEL-/
  GOS-/ZDG-/SPC-; los NP… no se muestran.
- Alarma: banner rojo en el Inicio (sin caché) y aviso en el POS
  (`agotados` en la respuesta de la venta). El cajero no ve costos.
- La migración 0007 creó los avisos de lo que ya estaba agotado.

## Precio por kilo en el POS (19/10/2026)

"Experimento" de Oscar: al consultar un alimento, ver cuánto sale el kilo.
La tarjeta del catálogo dice "15 kg · ₡3.993 el kg" y la línea de la venta
"₡59.900 c/u · ₡3.993 el kg". Lógica en `catalogo/por_kilo.py`:
- Contenido: `peso_valor`/`peso_unidad`; si faltan, la presentación SOLO si es
  un peso limpio ("15 kg", "500 g"; misma regla que `cargar_fichas_alimento`).
  Nunca desde el nombre. En producción (19/10) los 185 alimentos secos y
  húmedos tenían presentación limpia; 22 de 26 snacks también.
- Solo raíces Alimento, Snacks y premios, Arena y sanitarios (o con ficha de
  alimento): un jarabe de 30 ml "a ₡300.000 el litro" solo confunde.
- Precio con IVA, colones enteros; l/ml → "el litro". Pruebas:
  `catalogo/test_por_kilo.py`.

## Lo vendido, para reponer (20/10/2026)

Pedido de Oscar: "encuentro que se agotó y que quedan pocas, pero no sé qué se
vendió para reponer… con un rango de fechas". Desde el 26/11 es la pestaña
«Todo lo vendido» de `inventario:reponer` (ver «Reponer» más abajo).
- Rango: atajos Hoy · Ayer · 7 · 15 días · Este mes, o fechas a mano
  (`normalizar`: en orden, sin futuro, máx. 366 días). Por defecto 7 días.
- Facturas EMITIDAS; regalías cuentan; lo devuelto de esas ventas se resta.
- Estado: Agotado (0) · Quedan pocas (≤ `stock_minimo`) · Hay. Orden: estado,
  luego más vendido. Filtro por proveedor (de la ÚLTIMA compra recibida,
  `agotados._ultima_compra`) y "Solo agotados y con pocas".
- Código del proveedor con `agotados.codigo_proveedor`. Pruebas:
  `inventario/test_vendido.py`.
- De paso: `msg()` de Recibir mercadería vuelve a escribir `m.textContent=t`
  (la v6.2 lo había cambiado y rompía `core.test_seguridad_cabeceras`).

## Asistente: alimentos por ficha técnica y pantallas nuevas (20/10/2026)

Oscar quiere preguntarle a la barra "¿qué alimento le sirve a un gato con
bolas de pelo?" y que responda con la ficha técnica. Revisión previa: el
chat estaba conectado (Haiku 4.5, sin errores desde julio, números = Inicio).
- Herramienta `buscar_alimento` (todos los roles, sin costos) →
  `catalogo/recomendar.buscar`: traduce la necesidad a claves del vocabulario
  (`SINONIMOS`, comparación al inicio de palabra), filtra por especie, etapa,
  tamaño y tipo, y solo devuelve fichas con un motivo DECLARADO
  (`coincide_por`: necesidad, beneficio, texto oficial, proteína principal o
  lugar en la lista de ingredientes). Presentaciones en existencia con precio
  por kilo. Productos sin ficha (pasta de malta) van aparte, por nombre o
  descripción (`PALABRAS_SOLO_PRODUCTOS`).
- Hallazgo (20/10): ninguna ficha de gato declara "Control de bolas de pelo";
  la respuesta honesta es esa + Tabergat Malta. Producción tenía 120 fichas
  (repo 139: las 14 de 1st Choice no están cargadas y no hay productos 1st
  Choice) y 161 productos vinculados.
- Herramienta `lo_vendido` (gerente/contador) = `inventario/vendido.filas`.
- `SYSTEM_PROMPT_CHAT`: identidad ("sos parte de AllPet"), POS v2 (ventas en
  espera, redondeo, regalía, gaveta, precio por kilo), caja por billetes,
  Recibir mercadería v6.2, Lo vendido y Agotados, reglas de recomendación.
  `max_tokens` 1024 → 1500. Pruebas: `catalogo/test_recomendar.py`.

## Fichas al 100 % y lista "Alimentos sin ficha técnica" (20/10/2026)

- Oscar corrió CARGAR_FICHAS_ALIMENTO.bat: producción pasó a 139 fichas y
  186 productos vinculados (First Choice y Pink). Ojo: los 1st Choice se
  llaman "First Choice" en el ERP.
- Nuevas: 3 Gosbi Exclusive Grain Free (Adult Toy Duck, Adult Mini Fish with
  Lamb, Puppy Medium Fish with Lamb; verificadas contra gosbi.com en el
  navegador) y 6 Loving Pets (parciales: el fabricante no publica
  ingredientes). Los Sticks "unidad" se sumaron a las fichas existentes.
- Sin fuente oficial en línea (NO se cargaron fichas vacías; esperan la foto
  de la etiqueta): Balance Castrado, LR Weight Control, Weight Control 14.97,
  Skin & Coat; Red Oak High Performance (Corey Nutrition); Dukan/Dukat
  húmedos 85 g; NutriSource Soft & Tender Lamb y PureVita Kangaroo
  (descontinuados en el sitio); BEL-80052 (no existe ese sabor en el sitio).
  belinanutricion.com solo carga con navegador; gosbi.com ya no muestra EAN.
- `catalogo:sin_ficha` (/precios/sin-ficha/, gerente, tarjeta en Reportes →
  Inventario): alimentos y snacks activos sin ficha + fichas no verificadas
  con lo que falta. `recomendar.alimentos_sin_ficha` / `fichas_incompletas`.
  `buscar_alimento` devuelve `alimentos_sin_ficha` y el asistente lo dice.
- En el PC las fichas JSON están en CRLF: conservarlo al copiar.
- **Farmina N&D (09/11/2026)**: 10 fichas `farmina-nd-*.json` (Ancestral Grain
  perro/gato, Prime Adult Mini, Tropical Selection gato castrado cerdo y perro
  mini salmón) desde farmina.com/cr (sitio oficial para CR, en español):
  ingredientes y enriquecimiento copiados tal cual (verificados por huella
  contra la página) y análisis comparado campo por campo. Es la fórmula
  latinoamericana (sorgo, harina de vísceras); la FOTO del sitio muestra el
  empaque de EE. UU./Europa (espelta): falta confirmar contra una bolsa de la
  tienda. «Extracto etéreo» se guardó como «Grasa bruta». La página de Prime
  Adult Mini dice por error «cachorros de razas grandes»: se cargó como adulto.
  Buscador: grupo `nd` en `palabras_clave` («nd», «n d», «farmina»): «N&D» sin
  símbolos queda «n d» y «nd» no lo encontraba.

## Buscador "inteligente" en ERP y sitio (20/10/2026)

Pedido de Oscar: "comida perro cachorro" tiene que mostrar todos los
alimentos de cachorro (ninguno dice "comida"; la mitad dice "Puppy").
- UNA sola lista de sinónimos: `catalogo/palabras_clave.py` (`GRUPOS`,
  `IMPLICA`, `VACIAS`). `etiquetas(producto)` arma las palabras de búsqueda
  desde categoría (y madre), mascota, nombre/presentación (equivalencias
  español-inglés y abreviaturas: Ad, Hum, RP, GF, Gr Fr, tallas S/M/L) y la
  ficha técnica (especie, etapa —"todas" vale para cualquiera—, tamaño, tipo,
  necesidades, proteína). Un gato no recibe "puppy" ni un perro "kitten".
- Regla de búsqueda igual en todos lados: sin tildes, sin palabras vacías,
  plural simple, cada palabra al INICIO de una palabra del producto o de sus
  etiquetas ("pato" no trae "zapatos"; "salmón" no trae atún, "pescado" sí).
  Python: `coincide` / `filtrar` (Precios y chat `buscar_producto`). JS:
  `static/js/buscador.js` (POS, Recibir mercadería, Etiquetas; las vistas
  mandan `etiquetas` en el JSON con `etiquetas_por_id`, ~0,2 s por 600).
- API: `ProductoListaSerializer.etiquetas` (queryset con categoria__padre y
  ficha_alimento). allpetcr-web: `lib/busqueda.coincideProducto` las usa;
  la tolerancia a errores ("coyar") solo contra el nombre y con la misma
  primera letra (antes "pato" traía "gato").
- Pruebas: `catalogo/test_palabras_clave.py`; web `lib/busqueda.test.ts`.

## Código de La manada simple: ALP-22 (23/10/2026)

Pedido de Oscar: códigos fáciles de dictar. `manada.services._nuevo_codigo`
da ALP-<n> con un `Consecutivo` (tipo "ALP", bloqueo de fila; arranca
después de los cupones que ya existían). `normalizar_codigo` acepta
"alp 22", "ALP022" y "22" → ALP-22; los viejos AP-XXXXXX siguen valiendo.
Decisión de negocio informada: Oscar eligió SIN verificación aunque un
número seguido se puede adivinar (el riesgo es un 10 % de un solo uso por
código). Si aparece abuso, la opción preparada era mostrar en la caja los
últimos 4 dígitos del WhatsApp del dueño para confirmarlo.

## Fechas de vencimiento (24/10/2026)

Pedido de Oscar: escanear un alimento y anotar su fecha de vencimiento.
- Modelo `inventario.LoteVencimiento` (producto, fecha, cantidad, quién),
  migración 0008. La misma fecha para el mismo producto suma, no duplica.
- Pantalla `inventario:vencimientos` (cajero y gerente; tarjetas en
  Administración → Herramientas y en Reportes): escáner + Enter (código de
  barras/SKU exacto, o búsqueda inteligente), fecha "15/08/2027" o "08/2027"
  (= último día del mes; `interpretar_fecha`), unidades (por defecto las que
  faltan anotar). Tras guardar, el foco vuelve al escáner (`ok=1`).
- Las ventas NO tocan los lotes: `vencimientos.repartir` reparte la
  existencia actual desde la fecha más lejana hacia atrás (se supone que se
  vende primero lo que vence primero); lo que sobra queda "sin fecha".
- Pestañas: vencidos + 30 días, 60, 90, todos, y "Sin fecha" (Alimento y
  Snacks con existencia sin anotar). Pruebas: `inventario/test_vencimientos.py`.

## Recibir mercadería más clara (12/10/2026)

Oscar creó un producto nuevo desde "Recibir mercadería" y no encontró dónde
poner la cantidad: entraba con 1 y se cambiaba en una casilla de 52 px
rotulada "cant.". Ahora el formulario de producto nuevo pide **Cantidad que
llegó** y **De regalo** junto al costo por unidad, y cada línea de la compra
va en dos filas con rótulos completos (Cantidad · De regalo · Costo c/u ·
Ganancia %); lo recién agregado se lleva a la vista y parpadea.

Se corrigió de paso un error: la ganancia del formulario se heredaba a la
línea y al registrar se recalculaba el precio que se acababa de poner
(₡55.900 → ₡56.000 por el redondeo, o más bajo si había unidades de regalo).
El producto nuevo entra ahora con `gan: null`: queda el precio que se vio.

**Distribución (v5, 12/10/2026).** Pedido: "que absolutamente todo se pueda
ver bien". La lista de lo recibido va arriba con todo el alto; proveedor,
factura, forma de pago e IVA van abajo en dos filas junto a "Registrar" (paso
3). El chat de ayuda va abajo a la IZQUIERDA en esta pantalla (a la derecha
tapaba el botón de registrar) y la grilla tiene relleno abajo para que la
última fila suba por encima. "Cómo se usa" pasó a la barra de arriba. Con
alto ≤ 820 px los tres pasos se esconden. Probado en 1920×1080, 1366×768,
1280×720 y 390 px de ancho (sin desborde horizontal).

**Distribución v6 y descuento de factura (16/10/2026).** Pedido de Oscar: la
lista de lo recibido a la IZQUIERDA y en grande; el buscador a la derecha,
angosto. Cada producto va en UNA fila (nombre + precio · 4 casillas · subtotal);
si la lista queda angosta, `@container (max-width:800px)` baja las casillas.
Abajo: datos de la factura a la izquierda, totales y "Registrar" a la derecha.
El chat volvió a la derecha (ahora cae sobre el buscador, no sobre la factura).
- **Descuento de la factura**: el del pie, sobre el subtotal y ANTES del IVA
  (caso real Belina: ₡29.260 − ₡878 = ₡28.382; IVA ₡3.690 = 13 % de eso).
  `Compra.descuento`; `Compra.total` ya va neto; cada `LineaCompra` guarda su
  `total` de factura y su parte (`descuento`), repartida por
  `services.repartir_descuento` (proporcional, céntimos exactos, el sobrante a
  la línea más grande). `costo_real_unitario` = (total − descuento) / recibidas,
  así kardex y asiento cuadran con lo pagado.
- El descuento SÍ llega al precio calculado con "Ganancia %". La bonificación
  ya NO (25/11/2026): el precio sale del costo de una unidad pagada, porque el
  regalo no se repite (ver «Costo de reposición»).
- Bajo el IVA se muestra "13 % de ₡neto = ₡X" para comparar con el papel.
- Excel contable: columna "Descuento de la factura". La carga masiva desde
  Excel también lo tiene desde el 27/10/2026. Pruebas: `compras/test_descuento_factura.py`.

**v6.2 "Registrar" que no parece muerto (19/10/2026).** Oscar dijo que
"Registrar compra no hace nada" (Gosby); en producción el POST respondía 200 y
la registré yo (OC-00000017). Causa probable: sesión vencida, página trabada o
el aviso de 4 s que no vio. Ahora: el botón dice "⏳ Registrando…" mientras
trabaja; los errores quedan fijos (con ✕, se cierran con un clic) y los éxitos
se van solos; si la respuesta es el login → "se venció la sesión"; si no es
JSON → "el servidor tuvo un problema (código N), NO se registró"; a los 45 s
se aborta y se avisa que revise en Administración → Compras si quedó.

**Foto pesada en «Producto nuevo» (04/12/2026).** Oscar no podía crear un
producto: «No se pudo conectar con el servidor». Era la foto: el JSON con la
foto en base64 pasaba los 2,5 MB de `DATA_UPLOAD_MAX_MEMORY_SIZE` y Django
respondía un 400 en HTML. Ahora `achicarFoto` (nueva.html) la reduce en el
navegador a ≤ 1600 px en WebP (JPG si no hay WebP) y baja calidad/tamaño hasta
~1,3 MB; `producto_nuevo` atrapa `RequestDataTooBig` y responde JSON; el JS
distingue sesión vencida, error del servidor (código) y «se creó pero la
pantalla no se actualizó» (para que no lo creen dos veces). No se subió el
límite global. Pruebas: `compras/tests.FotoPesadaEnProductoNuevo`.

**Anular una compra desde su página (09/12/2026).** `compras:anular` con GET
muestra la compra (líneas, lo que entró y lo que hay hoy) y pide el motivo en
la página; POST anula como siempre. Antes solo se podía desde «Actividad» con
un `prompt()`, y esa pantalla lista las últimas 40 compras: una duplicada de
octubre ya no se podía anular. «Actividad» ahora enlaza a esa página.
Pruebas: `compras/tests.AnularDesdeSuPagina`.

## Cargar productos: factura → paquete .zip → una sola pantalla (27/10/2026)

Pedido de Oscar: "te subo la factura y vos te encargás de todo". Hay un chat
de Claude dedicado SOLO a esto. El flujo:
1. Oscar pasa la factura (PDF; el XML de Hacienda si lo tiene).
2. Claude arma UN .zip: la hoja de `compras:carga_masiva` (SKU con prefijo del
   proveedor, nombre de venta, cantidad, costo sin IVA, precio, regalías, marca,
   categoría, presentación, mascota, descripción, CABYS) + una foto por
   producto llamada `<SKU>.webp`.
3. Oscar lo sube en Compras → Cargar desde Excel con proveedor, factura,
   descuento e IVA del pie, revisa lo amarillo y confirma.

**Política de precios (decisión de Oscar, 27/10/2026):**
- Igualar el **precio REGULAR más bajo** (no ofertas) de la competencia entre
  las tiendas que lo tienen en existencia, verificado en línea el día de la
  factura. Base de dónde buscar: `Competencia_AllPetCR.xlsx` (9 tiendas,
  3-4/09/2026, en `Compras iniciales provedores/Catalogo competencia/`).
- Si no está ahí: El Delfín, La Vete, Hiper Mascotas, Tobipets, PetWorld.
- Si el más bajo deja menos del mínimo (15 % alimento y snacks, 30 % lo
  demás; sin IVA, con costo real): se pone el precio del mínimo y se le AVISA
  a Oscar para que lo revise.
- Si nadie lo vende: tabla de márgenes por categoría de
  `data/PRECIOS_AllPetCR.xlsx` (hoja Reglas), y se le avisa igual.
- Al final, precio bonito con IVA (`catalogo/precios_bonitos.py`).

**Lo que hace la pantalla** (`compras/carga_masiva.py`, docstring completo):
- `.zip` con el Excel + fotos por SKU o código de barras; foto sin fila =
  error; producto que ya tiene foto no se cambia (aviso). Las fotos esperan en
  `cargas_pendientes/<fecha>-<azar>/` (solo imágenes públicas; el Excel con
  costos viaja firmado) y se borran al confirmar; las abandonadas se limpian
  a las 2 h.
- Descuento de la factura (antes del IVA) → `crear_compra(descuento=)`.
- Columna CABYS (13 dígitos; no pisa uno puesto).
- Margen por fila con el costo real (descuento y regalías repartidos) sobre el
  precio sin IVA; bajo el mínimo → fila amarilla con el precio que daría el
  mínimo. NO bloquea. Mínimos: `CARGA_MARGEN_MINIMO_ALIMENTO` / `_OTROS`.
- Pruebas: `compras/test_carga_paquete.py`.

Sigue aparte (pendiente de mejorar): fichas técnicas de alimento (JSON en
git + `CARGAR_FICHAS_ALIMENTO.bat`).

## Ajustes de inventario (12/10/2026)

Pedido de Oscar: sacar el ajuste de Etiquetas y tener en Administración →
Herramientas una pantalla "Ajustes de inventario" para corregir existencias,
todos los datos del producto y su foto.

- `inventario:ajustes` (lista con buscador; escáner + Enter abre el producto)
  y `inventario:ajuste_producto` (una página por producto, tres formularios
  con `accion` = existencia / datos / foto). Solo gerente.
- Existencia: se escribe **lo que hay de verdad** (`ExistenciaRealForm`) y el
  sistema registra la diferencia como AJU por `registrar_movimiento`. Si se
  suman unidades y el producto no tiene costo, el costo es obligatorio; si
  tiene, se usa el promedio.
- Datos: `DatosProductoForm` (sin SKU, costo ni existencia). El precio pasa por
  `cambiar_precio` en la misma transacción, así queda en su historial.
- Foto: se guarda como `<sku>-<fecha>.<ext>` para que el sitio/Cloudflare no
  sigan mostrando la vieja; valida con `compras.views._validar_foto`.
- La lista NO filtra por existencia ni por activo (EXCEPCIÓN DELIBERADA,
  comentada en la vista). `/inventario/ajuste/` GET redirige a la nueva.
- Ojo: un ajuste no genera asiento contable (solo kardex). Si unidades
  faltantes venían en una factura ya registrada sin esa línea, lo correcto es
  completar la compra, no ajustar.

## Abrir cajas para vender por unidad (16/11/2026)

Pedido de Oscar: en Recibir mercadería, tomar un producto que trae sobres
individuales, «abrirlo» y vender el sobre suelto.
- La caja y la unidad son DOS productos (cada uno con precio, código de
  barras y existencia). `Producto.unidad_suelta` (FK a sí mismo) +
  `unidades_por_empaque` en la caja; migración catalogo 0015.
- `inventario/empaques.py` (docstring = reglas): `crear_unidad` (hereda
  categoría, marca, mascota, IVA, CABYS, foto, descripción y ficha; pide
  nombre, precio, código de barras y presentación; SKU `<caja>-U`; el peso
  NO se divide), `vincular_unidad` (escanear un producto que ya existe),
  `abrir_empaque` → kardex tipo nuevo **ABR** «Apertura de empaque» con un
  documento `APE-…`: −n cajas y +n×N unidades al costo promedio de la caja / N.
  Sin asiento contable (misma cuenta de Inventario; solo céntimos de
  redondeo). ABR está en `SALIDAS_QUE_AGOTAN`: abrir la última caja la
  marca agotada. Migración inventario 0009 (solo choices).
- Pantallas (gerente): `inventario:abrir` (lista, las configuradas primero) y
  `inventario:abrir_producto`. Enlaces: «📦 Abrir cajas» en la barra de
  Recibir mercadería, tarjeta en Administración → Herramientas y en la ficha
  de Ajustes de inventario. El cajero NO abre cajas (pendiente si Oscar lo
  pide: abrir desde el POS cuando el sobre está en 0).
- Pruebas: `inventario/test_empaques.py`.
- **Revisión del 09/12/2026** (Oscar: «es complejo, no me ha servido»). Lo
  único abierto en producción quedó AL REVÉS (07/12): «Pats individuales»
  (₡120) configurado como caja de 50 «Sabanillas» (₡5.990) y abierto 2 veces:
  +100 sabanillas y su promedio bajó de ₡3.040 a ₡252. Ahora: `_validar_par` y
  `crear_unidad` frenan una unidad que vale más (precio o costo) que su caja;
  `deshacer_apertura` revierte una APE- con el costo exacto con que entraron
  las unidades (`registrar_movimiento(revertir_costo=True)`; ±1 céntimo) y
  deja filas `DES-APE-…`; botón «Deshacer» en «Últimas aperturas»;
  «Crear/Usarlo y abrir 1 paquete ahora» configura y abre en un paso;
  la frase «Abrir 1 «X» = entran N «Y»»; aviso si el producto abierto es la
  UNIDAD de otro; nombre sugerido sin «(paquete de 4)» (`nombre_para_unidad`).
  Pruebas: `test_empaques.RevisionDel0912`.
- **Pantalla simple (09/12/2026, misma tarde).** Oscar seguía enredado con
  las pestañas «Es nuevo / Ya existe» y los botones «Usarlo / Solo vincular»
  (escaneó el código del MISMO paquete). Ahora la primera vez son DOS
  preguntas («¿cuántas trae adentro?», «¿a cuánto cada una?») y UN botón
  «📦 Abrir 1 paquete» (`accion=configurar`): crea la suelta con el nombre
  sugerido y abre 1 (sin paquetes: «Guardar»). Nombre, código de barras,
  presentación y «la suelta ya existe» van en «Más opciones». Guía de precio en
  vivo (`empaques.guia_precio`: costo de DECISIÓN del paquete ÷ N, mínimo 15 %
  alimento y snacks / 30 % lo demás, margen del precio escrito). Se dice
  «paquete» y «sueltas» en vez de «caja» y «unidades». Pruebas:
  `test_empaques.PantallaSimple`.

## Campañas con sorteo: Navidad AllPet 2026 (16/11/2026)

Pedido de Oscar: sorteo de una canasta de 15 productos el 24/12/2026,
inscripción gratis en web o tienda, «doble puntaje» por compras de más de
₡20.000 y envío gratis web en Heredia; reemplaza el 10 % de bienvenida. El ERP
es la fuente oficial de participantes, números y resultados.
- **Los «puntos» son números de rifa** (Oscar, 16/11): no hay sistema de puntos
  canjeables. 1 por inscribirse + 1 por CADA compra de un inscrito + 1 de bono
  si la compra SUPERA el umbral (₡20.000 exactos no). Sorteo parejo POR NÚMERO.
- App `campanas`: `Campana` (BOR/ACT/CER/SOR/FIN, una activa por empresa,
  `es_demo`), `Participante` (uno por cliente; canal WEB/TIE; `origen_visita`
  vacío = «origen desconocido»), `NumerosVenta` (foto vigente por venta:
  habituales, bono, revertidos, monto evaluado/vigente, margen),
  `MovimientoNumeros` (libro; saldo = suma), `Sorteo` (lista congelada JSON +
  huella SHA-256), `Adjudicacion` (ganador y suplentes), `CanastaProducto`,
  `EntregaPremio`. Permiso `campanas.sortear` (superusuario siempre).
- Reglas SOLO en `campanas/reglas.py` (docstring = definiciones): monto
  evaluado = `FacturaVenta.total` (después de descuentos, cupón, promo y
  redondeo; sin envío). `acreditar_venta` va al final de `registrar_venta`;
  `recalcular_venta` en `anular_factura` y `registrar_devolucion` (solo baja).
  Ninguna falla de la campaña tumba la venta (se loguea).
- Bienvenida: `manada.services.regalia_para_nuevos` es la ÚNICA puerta de
  cupones nuevos; `reglas.bloquea_bienvenida` la cierra mientras corre una
  campaña con `reemplaza_bienvenida` y, al finalizar, según `despues`. La API
  `manada/regalia/` responde `activa: false`. Cupones viejos siguen valiendo.
- **Pedidos web por confirmar** (`pedidos.PedidoPorConfirmar` +
  `pedidos/por_confirmar.py`): el sitio los anota antes del WhatsApp y recibe
  WEB-n; la caja los carga («🌐 Pedidos web») y `registrar_venta(pedido_web=,
  envio_costo=)` los liga a la venta (canal WEB). No aparta inventario.
  Anular la venta reabre el pedido. Los `Pedido` de pasarela acreditan en
  `crear_pedido` y se revierten al cancelar.
- Sorteo (`campanas/sorteo.py`): congelar (solo después del cierre; se puede
  recongelar antes de sortear y queda la versión previa) → `secrets.randbelow`
  sobre el total de números → suplentes sin repetir persona. Segunda pulsación
  devuelve lo guardado (bloqueo de fila). `no_respondio` sube al suplente.
  `entregar` = venta de regalía (kardex REG, asiento de gasto) + constancia.
- Pantallas `campanas:*` (gerente): lista, nueva (`?plantilla=navidad` llena el
  borrador de bases con «[POR DEFINIR]», que IMPIDE activar), detalle con
  pestañas Resumen (monto, zonas, vigencias: lo que Oscar pidió ver antes de
  activar) · Participantes · Sorteo · Canasta y entrega · Resultados
  (`medicion.py`, docstring = definiciones y límites). Acta imprimible y CSV.
- Caja: franja verde `#campFila`, diálogo `dlgCamp`, casilla 🎄 en Unir,
  `ventas:campana_cliente`, `campana_inscribir`, `pedidos_web`. Comprobante:
  `FacturaVenta.numeros_del_sorteo` en tiquete impreso, de pantalla y recibo.
- API (token del sitio): `campana/`, `campana/inscripcion/`,
  `campana/participante/`, `campana/beneficios/`, `pedidos/por-confirmar/` y
  `pedidos/por-confirmar/<WEB-n>/?telefono=`. Montos como texto "20001.00".
- Demostración (`campanas/demo.py`): 14 clientes ficticios INACTIVOS, sin
  ventas ni inventario; nunca es «la vigente».
- Zonas: «cantón / distrito», sin tildes; «Heredia» sola incluye Varablanca,
  por eso la plantilla trae los 4 distritos cercanos.
- Pruebas: `campanas/tests.py`, `campanas/test_integracion.py`.
- **Bases decididas (17/11/2026)**: no participan los dueños (Oscar y
  Francisco), sus familiares sí; el nombre de quien gane se publica en las redes
  y al participar se autoriza. Migración `campanas/0002` deja la campaña
  `navidad-2026` en BORRADOR con esas bases (o corrige un borrador con «[POR
  DEFINIR]»); nunca la activa. `reglas.activar` mueve `inicio` al momento de
  activar si el borrador traía uno pasado. Caja: el «sí» menciona la
  publicación del nombre.
- **Dirección pública** (17/11/2026): «25 m al norte, en diagonal a FarmaValue
  Heredia», en `core/tienda.py` (catálogo PDF, correo de bienvenida, bases,
  asistente). `core/test_direccion.py` falla si vuelve la vieja. La dirección
  FISCAL de `Empresa` (factura electrónica) es otra y no se tocó.

## Costo de reposición: el regalo del proveedor no infla el margen (25/11/2026)

Caso real: NutriSource Cat-Kitten 12 lb de la compra del 26/09, pagado 1 + 1 de
regalo. El costo promedio quedó a la mitad (correcto para la contabilidad) y la
cifra gris del POS decía 54 % de descuento máximo donde, contra lo que cuesta
volver a comprar el saco, había ~8 %. En caja se dio un descuento de más.
- `catalogo/costos.py` (docstring = reglas). **Costo de reposición** = lo que
  costó UNA unidad FACTURADA en la última compra recibida ((total − descuento
  de la factura) ÷ facturadas, sin repartir bonificadas; líneas solo de regalo
  no cuentan; unidad suelta = caja ÷ N). `costo_para_decidir` = el MAYOR entre
  promedio y reposición. Decisión de Oscar: «Reposición».
- Se usa en: tope del POS (`_filas_pos`), piso de caja SOLO cuando la línea
  lleva descuento de caja, cupón o redondeo (sin descuento o con una promo ya
  decidida por el gerente sigue el promedio: no frenar el precio de lista ni
  las promos activas), máximo sin perder y bloqueo al activar promociones, y
  el margen de la carga desde Excel (`costo_reposicion_fila`).
- **Todo lo que muestra margen o propone costo** (Oscar, 25/11: «que no
  induzca a ningún error»): `Producto.costo_decision` / `costo_rebajado` y
  `margen_pct`, `markup_pct`, `ganancia_unitaria` ya usan el costo de
  decisión → Precios (columna «Costo» + «prom. ₡X por regalo»), ficha de
  precio, Ajustes de inventario («Cuesta reponerlo»), admin (changelist
  anotado sin N+1, `costos.anotar`) y el chat (`productos_menor_margen`).
  Recibir mercadería: el costo propuesto al agregar es el de la última unidad
  PAGADA (antes el promedio, que con un regalo viene a la mitad), y el precio
  con «Ganancia %» y la «ganancia de hoy» salen de `costoParaPrecio` (sin
  repartir el regalo; reemplaza la decisión del 16/10). El aviso dice los dos
  costos: el de inventario y el del precio.
- NO cambia: `costo_promedio`, kardex, asientos, costo de ventas, ganancia
  del mes y reportes de ventas (usan el costo de cada venta), valor de
  inventario.
- Revisión: `inventario:costos_regalias` (gerente, tarjeta en Reportes →
  Inventario): «Costo rebajado por regalos» (promedio ≥ 3 % bajo reposición,
  tope antes → ahora, compra con regalo) y «Se venden perdiendo» (precio sin
  IVA < reposición). Solo lee. Pruebas: `catalogo/test_costos.py`.

## Reponer: una sola pantalla para el pedido (26/11/2026)

Oscar: «revisá muy bien los reportes de agotados y qué reponer… unificarlos,
que sean más fáciles de entender y usar, y el Excel… poder ponerle fechas
(saber qué se vendió esta semana)». Antes había tres: Lo vendido (20/10),
Qué reponer (05/11) y Agotados (02/10), con criterios distintos de «pocas».
- Pantalla `inventario:reponer` (gerente) y Excel `inventario:reponer_excel`,
  ambos de `inventario/reponer.datos` (docstring = reglas). Las direcciones
  viejas (`inventario:agotados`, `inventario:vendido`, sus Excel y
  `core:reporte_reposicion`) REDIRIGEN con lo equivalente. `core/reposicion.py`
  y las plantillas viejas se borraron.
- Fechas: Hoy · Ayer · Esta semana (lunes a hoy) · Semana pasada · 7 · 15 ·
  30 días · Este mes · Mes pasado, o a mano (`vendido.rango_de_atajo` /
  `normalizar`). Por defecto 30 días. «Pedir para» 15/30/45 días.
- Pestañas: Para pedir (agotados, pocas o Pedir > 0; más agotados abiertos
  que no se descartaron) · Todo lo vendido · Agotados (decisión en línea,
  POST a la misma URL) · Ya repuestos.
- Venta por día = vendidas netas ÷ días CON existencia (resta los tramos de
  `Agotamiento` y los días antes de `creado_en`; piso 7 días). Rango < 7 días
  → el Pedir usa los últimos 30. Pedir = ceil(diaria × días − stock), 0 sin
  ventas o con «No comprar más». Pocas = ≤ mínimo o alcanza ≤ 7 días.
  Costo = reposición (`catalogo.costos`), si no el promedio. Proveedor = el de
  la última compra con unidades pagadas. Unidad suelta: «se pide por caja».
- Excel: hoja Resumen + una por proveedor; «Pedir» amarillo editable,
  Subtotal y totales en fórmula.
- Chat `lo_vendido` = `vendido.filas` = pestaña «Todo lo vendido» (mismo
  estado y Pedir). KPI «Stock bajo» del Inicio → `core:reporte_stock` (es lo
  que cuenta). Pruebas: `inventario/test_reponer.py`, `test_agotados.py`,
  `test_vendido.py`.

- **Proveedores y entregas (26/11, segunda parte)**: `compras:proveedores`
  (gerente; botón en Reponer y tarjeta en Administración → Herramientas):
  ficha editable de cada proveedor (contacto, celular con WhatsApp, correo,
  razón social, cuenta, bodega, catálogo, pedidos en línea, horario en
  palabras) y los datos que usa el cálculo: días de pedido, hora límite, días
  de entrega y días mínimos (migración compras 0008). `compras/entregas.py`
  (docstring = reglas): `llegada()` = si se pide ahora, qué día llega (sin
  días de entrega = lunes a sábado). Carga desde el Excel de Oscar
  (ENTREGAS_PROVEDORES.xlsx, una hoja por proveedor): vista previa firmada,
  cada hoja se asigna a un proveedor (sin coincidencia = «no cargar» hasta
  que elija), solo llena lo que trae, **usuario y contraseña NO se importan**.
  Del horario solo se leen días con nombre completo, «un/dos días», «72 h» y
  «antes de las 5pm» («M y J» es ambiguo y queda para marcar a mano). El
  Excel real tiene teléfonos, cuentas y claves: NUNCA al repo.
- En Reponer: «Quedan pocas» = se acaba antes de que llegue un pedido de hoy
  (7 días si no se sabe); Pedir = diaria × (días elegidos + días hasta que
  llega) − stock. Columna proveedor con «Llega vie 27/11»; filtrando por
  proveedor sale su ficha arriba; el Excel pone contacto y llegada en cada hoja.
- **El Excel de cada pestaña (10/12/2026).** Oscar: «al generar el Excel siempre
  me genera la misma información». El código ya filtraba por pestaña (probado:
  `ExcelDeCadaPestana` compara pantalla y Excel), pero los cinco se bajaban como
  `pedido_<fechas>.xlsx` con la misma portada: se abría el de la pestaña
  anterior. Ahora `reponer.nombre_archivo` («para_pedir_…», «agotados_…»), la
  hoja Resumen arranca con el NOMBRE DE LA PESTAÑA en grande + qué trae
  (`EXPLICA`) y cada hoja de proveedor dice la pestaña; el botón dice «⬇ Excel de
  «Para pedir»» y bajo las pestañas va la misma explicación.
- **Canasta del pedido (11/12/2026).** Oscar: que Reponer sea «como un carrito
  de compras» de la web: agregar lo que se va a pedir con su cantidad, ver la
  canasta y sacar de ahí el Excel, una hoja por proveedor. Docstring de
  `inventario/canasta.py` = reglas. `inventario.LineaCanasta` (OneToOne con el
  producto, cantidad > 0; migración inventario 0010): UNA canasta por empresa,
  COMPARTIDA (Oscar y Francisco en computadoras distintas), en la base. Cada
  fila de las pestañas (menos «Ya repuestos» y «No se vende») trae casilla con
  el «Pedir» calculado + «🛒 Agregar» / «✓ En la canasta» / ✕; POST a
  `inventario:reponer_canasta` (accion poner/quitar/sacar; JSON con
  `X-Requested-With: fetch` desde `static/js/canasta.js`, si no vuelve a
  `volver`, solo rutas locales). Pestaña `ver=canasta` (última, con la cuenta):
  `datos` toma los ids de la canasta y `pedir` = lo que pusieron (`sugerido` =
  el cálculo), ordenada y agrupada por proveedor (`grupos`: tarjetas con
  productos, unidades, total, llegada y «Ya se le pidió: sacarlo de la
  canasta»), «Vaciar toda la canasta». Excel `pedido_canasta_<hoy>.xlsx`, misma
  hoja por proveedor, nota «El cálculo sugería N». Nada se borra solo.
  Pruebas: `test_reponer.CanastaDelPedido`.
- **Una sola lista por prioridad (11/12/2026, segunda parte).** Oscar: «Ya
  repuestos no me sirve; en Para pedir incluí todo lo vendido y los agotados en
  la misma lista, por prioridad según lo que queda; ahí se decide no comprar
  más, sale de la lista y va a una nueva "No volver a pedir"». Pestañas:
  `VISTAS` = pedir · dormido · no_pedir · canasta («Todo lo vendido»,
  «Agotados» y «Ya repuestos» se quitaron; `ver` viejo → pedir; `datos`
  acepta todavía `ver="vendido"` solo para el chat, `vendido.filas`). «Para
  pedir» = vendidas ∪ agotados abiertos − descartados, SIN filtrar por Pedir;
  orden: agotados (más venta diaria arriba), luego `alcanza` ascendente, sin
  ritmo al final. Modelo `inventario.NoVolverAPedir` (OneToOne, nota, quién,
  cuándo; migraciones 0011 y 0012, que pasó los agotados abiertos con «No
  comprar más»). Se decide por `inventario:reponer_canasta` (accion
  `no_pedir` / `volver_pedir`): marca y saca de la canasta, y copia la
  decisión al aviso de agotado abierto (apaga la alarma del Inicio). Poner en
  la canasta un agotado «Por decidir» = «Volver a pedir». La pantalla
  `reponer` ya no recibe POST (el select de decisiones se quitó).
- **Diseño «estilo Apple» (11/12/2026, tercera parte).** Oscar: «reordená la
  información, la foto más grande, sin la cantidad sugerida, super amigable».
  La tabla de 9 columnas pasó a filas `.it` (grid: foto 96 px · etiquetas,
  nombre, códigos y proveedor · tres números grandes —quedan, vendidas,
  alcanza; en la canasta el subtotal— · decisión). Pestañas = control
  segmentado `.seg`. La casilla de cantidad viene EN BLANCO (`required`,
  placeholder «Cant.»; solo trae número si ya está en la canasta); se quitó la
  columna «Pedir»/«Sugería», el filtro «Pedir para» y la nota «sugería» del
  Excel de la canasta. El cálculo de «Pedir» sigue en `datos` y en el Excel de
  «Para pedir». `canasta.js` busca la fila con `.closest('.it')`.
- **Revisión de diseño (11/12/2026).** Oscar aprobó las seis mejoras:
  (1) «Para pedir» en tres `details.sec`: Agotados y Se acaban pronto abiertas,
  Con existencia cerrada (`datos` ordena primero por estado; `resumen.hay` y
  `resumen.por_decidir`); buscador `#rpBuscar` (sin tildes, todas las
  palabras, «/» lo enfoca). (2) Barra fija `#cnBarra` abajo con productos y
  costo (`canasta.resumen` trae `total`; el JSON también) y el asistente
  plegado en un círculo a la izquierda en esta pantalla (CSS sobre
  `#allpet-chat-dock`, se abre al pasar el mouse o al escribir). (3) Botón
  «Agregar» suave hasta que hay cantidad (`.listo`); Enter agrega y pasa a la
  casilla siguiente a la vista. (4) Un dato por estado: agotado = vendidas +
  «N días sin existencia»; los demás = quedan, vendidas, «N días» alcanza.
  (5) Los números del resumen filtran (`data-filtro`); «Por decidir» rojo pasó
  a etiqueta gris «Sin decidir» + filtro. (6) Cuatro atajos de fecha
  (`reponer.ATAJOS_PANTALLA`; los otros siguen por dirección) y sin código de
  barras en la fila si hay código del proveedor. La fila vive en
  `templates/inventario/_reponer_fila.html`; filtros en `static/js/reponer.js`.
- **Buscador con sinónimos y errores (11/12/2026).** La vista pone en cada fila
  `etiquetas` (`palabras_clave.etiquetas_por_id`, las de la caja) → `data-etq`.
  `reponer.js` usa `coincideTodasLasPalabras` de `static/js/buscador.js`, y
  SOLO si eso no encuentra nada, `coincideConErrores` (nuevo, en el mismo
  archivo; la caja no lo usa): compara cómo suena (`comoSuena`: ll=y, v=b,
  z=s, ce/ci=se/si, sin h), misma primera letra, 1 letra de diferencia (2 con
  7 letras o más), también contra el comienzo de la palabra; avisa «No
  encontré X tal cual». Con tope 2 en palabras cortas «pelto» traía «pollo».
- **No se vende** (pestaña `ver=dormido`, `reponer.dormidos`): con existencia
  y sin una venta en el rango, que ya estaban antes del rango (ni creados ni
  comprados dentro); valor = existencia × costo PROMEDIO (lo que costó lo que
  hay); de más a menos plata parada; Excel propio. Pruebas:
  `compras/test_entregas.py`, `inventario/test_reponer.py`.

## Envío pagado junto con la compra (26/11/2026)

Oscar: «el cliente nos paga el producto + el Uber en el mismo SINPE; todos los
días tenemos diferencias al cierre». Docstring de `ventas/envios.py` = reglas.
- Decisiones de Oscar: se cobra LO MISMO que el Uber (la tienda solo pasa la
  plata) → NO es venta: `FacturaVenta.envio` / `envio_medio` / `envio_pago`
  (migración ventas 0014), fuera de `total`, sin IVA, sin sorteo, sin reportes
  de ventas (confirmar con el contador). Al mensajero se le paga de varias
  formas: `PagoEnvio` TIE (tarjeta/app de la tienda → Bancos), CAJ (efectivo
  de la gaveta) o SOC (tarjeta personal de un socio → 2404 «Por reembolsar a
  socios»). Si el cliente le paga directo al mensajero, no se anota.
- `registrar_venta(envio={"monto","pago"})`: mismo medio de la venta; en MIX
  el envío sale del SINPE, si no tarjeta, si no efectivo (`repartir_mixto`;
  si la venta queda de un medio, pasa a ese medio). Vuelto sobre venta +
  envío. No se fía ni va en un cambio.
- Cierre: `esperado_por_medio` suma envíos TAR/SIN; efectivo por
  MovimientoCaja tipo ENV (+ cobrado en efectivo, − pagado de la gaveta;
  migración caja 0006). `resumen_cierre["envios"]` en pantalla, tiquete y correo.
- Asiento «Envío FV-…»: medio → 2403 «Envíos por pagar al mensajero» → pago
  (2403 siempre en cero). Anular deshace todo; devolución no toca el envío;
  `cambiar_medio` no se permite con envío (anular y repetir).
- POS: «🛵 Agregar envío» bajo el total (diálogo `dlgEnvio`), «Total a
  cobrar» = venta + envío, viaja en las ventas en espera; la última venta dice
  «Sacá ₡X de la gaveta para el mensajero» si es CAJ (y la gaveta se abre).
  Tiquete (orden pedido por Oscar el 30/11): «Envío (mensajero)» debajo del
  IVA y el TOTAL grande de último = venta + envío (se quitó «TOTAL PAGADO»;
  en pantalla igual). Sin envío, el tiquete no cambia. Pruebas: `ventas/test_envios.py`.

## Factura proforma desde la caja (11/12/2026)

Pedido de Oscar: botón «Proforma» junto a Efectivo/Tarjeta/SINPE/Mixto, «una
factura proforma con el mismo formato de la factura digital». Docstring de
`ventas/proformas.py` = reglas.
- Es una cotización: no saca inventario, no toca caja ni contabilidad, no da
  números del sorteo ni usa cupón; el carrito NO se vacía. Se cotiza aunque no
  haya existencia. Vale `VALIDEZ_DIAS` = 8 días. Número `PRO-00000001`
  (`Consecutivo` tipo PRO).
- Precios: `ventas.services.precio_linea`, sacada de `registrar_venta` ese día
  (misma función para cobrar y cotizar: promoción, % o precio final, regalía,
  piso de costo y tope del cajero; gerente con los mismos permisos). Prueba de
  equivalencia: `test_proforma.test_cotiza_lo_mismo_que_cobraria_la_caja`.
- `ventas.Proforma` (migración ventas 0016): foto de las líneas en `detalle`
  (JSON), totales, `nombre_cliente`, `correo`, `nota`, `valida_hasta`. Tiene
  `lineas.all()` y `descuento_sin_redondeo` para que `ventas/factura.html` la
  dibuje con `es_proforma=True` («Factura proforma», «Válida hasta», bloque
  «Condiciones», sin método de pago, leyenda «cotización sin valor fiscal»).
- POS: botón `.proforma` (F6) → `dlgProforma` (a nombre de, correo, nota) →
  POST `ventas:proforma_crear` → abre `ventas:proforma` en otra pestaña (la
  pestaña se abre en el clic para que no la bloqueen). Correo:
  `ventas:proforma_enviar` (PDF adjunto si hay Chromium; sin servicio de
  correo responde 503 y sugiere imprimir/guardar PDF). Cajero y gerente.
- Foto de cada producto en la proforma, 84 px (12/12/2026, Oscar):
  `Proforma.lineas` trae `foto_de` (el Producto, `in_bulk`) y la plantilla usa
  `{% foto_producto l.foto_de 84 %}` solo con `es_proforma`; el nombre sigue
  siendo el guardado. Vigencia de 8 días confirmada por Oscar.
- Pruebas: `ventas/test_proforma.py`.

## Reclasificar productos con categorías nuevas (12/12/2026)

Oscar mandó «Reclasificacion_productos_AllPet_12-12.xlsx» (362 filas): crear
categorías, renombrar dos, mover productos y corregir mascotas, con resumen
ANTES de guardar. Se hace por la pantalla de siempre, `catalogo:completar`
(subir → revisión → Confirmar); docstring «RECLASIFICAR…» de
`catalogo/completar.py` = reglas.
- Hoja «Categorías nuevas» (Acción · Dónde · Nombre): «Crear categoría
  principal» / «Crear subcategoría» (Dónde = madre o «(principal)») y «Cambiar
  nombre» con ««Viejo» → «Nuevo»». `_leer_acciones` decide crear / renombrar /
  ya existe / ya hecho / error; `aplicar_categorias` lo hace en la MISMA
  transacción que los productos (firma `{"cambios", "acciones"}`; la firma
  vieja de lista sigue valiendo). Subir el mismo archivo dos veces no duplica.
- Hoja de productos: la primera con encabezado SKU; columnas «Categoría nueva»
  y «Mascota nueva» mandan sobre las comunes. «(se queda)», «(vacía)» y «-» =
  no tocar ese campo. Fila con «?» en la mascota = NO se toca nada de esa fila
  (la revisa Oscar) y sale en el recuadro «No se tocan».
- Una categoría destino que ni existe ni se crea en la hoja = error de fila.
- Pruebas: `catalogo/test_reclasificar.py`.

## Reemplazar fotos por zip (17/12/2026)

Oscar: cambiar la foto de productos que YA existen (la carga desde Excel solo
pone foto a los nuevos). Docstring de `catalogo/reemplazar_fotos.py` = reglas.
- Pantalla `catalogo:fotos_reemplazar` (/precios/fotos/reemplazar/, gerente;
  tarjeta en Administración → Herramientas). Un .zip con `<SKU>.webp|jpg|png`
  → vista previa (foto de hoy y nueva; nada cambia) → «Cambiar N fotos».
- Código = SKU exacto (o con otras mayúsculas); si no existe, o hay dos, o la
  foto es idéntica a la actual, no se toca y se dice por qué. La foto NO se
  procesa (llega lista); se valida con `compras.views._validar_foto`.
- Se guarda como `<SKU>-<fecha>.<ext>` (dirección nueva: el sitio y las
  cachés la ven enseguida). Las nuevas esperan en `cargas_pendientes/` como en
  la carga desde Excel; la lista viaja firmada (1 h).
- La foto ANTERIOR no se borra: `catalogo.ReemplazoFoto` (migración catalogo
  0020) guarda anterior y nueva por lote `FOT-…`. «Deshacer» vuelve la
  anterior; «Quedaron bien: borrar las fotos anteriores» las borra (nunca una
  que use otro producto).
- Escoger cuál se queda (18/12/2026, pedido de Oscar): en la vista previa
  cada producto se toca para alternar verde (poner la nueva) / gris (se queda
  la de hoy); se envía `elegir=1` + `usar=<producto_id>` y solo esos se
  cambian (`solo_elegidas`); las fotos en espera no usadas se borran ya. En
  «Últimos cambios», «↩ Dejar la anterior» por producto (`accion=deshacer_uno`)
  vuelve solo esa; «Deshacer todo» y «borrar las anteriores» siguen por lote.
- Pruebas: `catalogo/test_reemplazar_fotos.py`.

## Bancos, pagos a proveedores y «La plata» (16/12/2026)

Oscar preguntó si «¿Cómo vamos?» considera las compras. No: la ganancia usa el
costo de LO VENDIDO (correcto para la ganancia). Faltaba ver la plata, y se
encontró un hueco: no había cómo registrar el pago de una compra a crédito
(`Proveedor.saldo` solo subía). Tiene cuentas en Banco Nacional, BAC y
Davivienda. Docstrings de `core/bancos.py`, `compras/pagos.py` y
`core/plata.py` = reglas.
- **Bancos** (`core/bancos.py`, decisiones de Oscar): datáfono → BN; SINPE
  Móvil → Davivienda, pero hay clientes que transfieren a BN o BAC; lo que se
  paga a proveedores sale del banco que se elija cada vez. La contabilidad
  sigue con UNA cuenta «Bancos» (1102); el banco vive en el documento:
  `FacturaVenta.banco_sinpe` (vacío = Davivienda), `Compra.banco` (solo
  contado), `PagoProveedor.banco`, `RetiroCaja.banco` (depósito). Migraciones
  ventas 0017, compras 0009, caja 0007.
- **Caja**: F3/SINPE abre `dlgSinpe` «¿A qué banco llegó?» (Davivienda arriba
  y con Enter; BN/BAC = transferencia) y cobra con `banco_sinpe`. Mixto: un
  select junto al monto de SINPE. `registrar_venta(banco_sinpe=)`.
- **Compras**: Recibir mercadería y la carga desde Excel piden «¿De qué banco
  se pagó?» si es de contado (la pantalla lo exige; el servicio no, para no
  romper llamadas viejas).
- **Pagos a proveedores** (`compras:pagar_proveedor`, gerente; botón «Pagar»
  en Proveedores cuando se le debe): monto (≤ saldo), banco, fecha (puede ser
  pasada), comprobante. Asiento CxP (2101) contra Bancos; número `PP-…`. No se
  borra: «Anular» con motivo revierte saldo y asiento. Se paga a cuenta del
  saldo, no factura por factura.
- **«La plata»** en `core:tablero` (decisión de Oscar: entradas y salidas por
  banco, NO el saldo): cobrado por medio (`ventas.pagos.por_medio`), pagado a
  proveedores (contado + pagos), cobrado − pagado, compras del periodo
  (contado/crédito), tabla por banco, «Se les debe» (saldo de hoy) e
  inventario al costo al empezar y terminar (del kardex). No ve gastos
  pagados fuera del ERP ni transferencias entre bancos.
- Depósito de efectivo (Sacar efectivo → Por depositar) pide el banco.
- Pruebas: `compras/test_pagos.py`, `core/test_plata.py`.
- Ojo (16/12/2026): `manada.test_duracion` tiene 8 pruebas que fallan también
  SIN estos cambios (dependen de la hora del reloj); no son de esto.

## Buscador de cliente en la caja (15/12/2026)

Oscar: en Vender, «una barra de búsqueda por nombre, teléfono o cualquier otro
dato que tenga registrado el sistema del cliente». La lista desplegable pasó a
ser la barra `#cliBuscar` con resultados (`#cliLista`; flechas, Enter, Esc, ✕).
- `ventas.views.pos` manda en `datos-clientes` también `telefono`,
  `identificacion` y `mascotas` (nombres, de `manada.Mascota`).
- Busca en el navegador, palabra por palabra y sin tildes, en nombre, correo y
  mascotas; lo que es solo dígitos (≥ 3) se busca en teléfono y cédula sin
  guiones ni espacios. Un cliente creado en esa pestaña se busca por nombre.
- **El `<select id="cliente">` sigue existiendo, escondido**, y es la fuente de
  verdad (cobro, ventas en espera, casilla dorada, campaña). Su propiedad
  `value` está interceptada (`Object.defineProperty`) para que la barra se
  repinte cuando otro código hace `selCli.value = …`. No quitar eso.
- Pruebas: `ventas/test_buscar_cliente.py`.

## Cambiar el precio desde Etiquetas (15/12/2026)

Oscar: en la pantalla de reimprimir etiquetas, poder cambiar el precio «de la
forma más simple posible». En `inventario:etiquetas`, el gerente toca el precio
de la tarjeta (✏️), escribe el nuevo (con IVA, colones enteros) y Enter.
- POST `inventario:etiqueta_precio` (solo GERENTE) → `catalogo.services.cambiar_precio`
  (queda en el historial, motivo «Desde Etiquetas») y la etiqueta vuelve a
  PENDIENTE (la pegada tiene el precio viejo). Responde el margen
  (`margen_pct`, costo de decisión); si es negativo, aviso rojo.
- Después el foco va al botón Imprimir: otro Enter saca la etiqueta nueva.
- El cajero ve el precio como texto (`PUEDE_PRECIO = false`).
- Pruebas: `inventario/test_etiqueta_precio.py`.

## Colores disponibles de un producto (11/12/2026)

`Producto.colores` (texto, opcional; migración catalogo 0019) y
`Producto.lista_colores`. Reglas en `catalogo/colores.py`: se guarda
normalizado «Rojo, Azul, Negro» (`Producto.save`), sin repetidos. Se llena en
Recibir mercadería (producto nuevo, `npColores`), en la carga desde Excel/.zip
(columna «Colores»; en un existente solo si no tenía), en Ajustes de
inventario y en el admin. API: `colores` (lista, vacía si no tiene) en lista y
detalle del catálogo. No hay existencia por color (cada color con existencia
propia = otro producto). Pruebas: `catalogo/test_colores.py`.

## Cambios y devoluciones desde la caja (24/11/2026)

Caso real: pechera XL comprada por SINPE, cambiada por una XXL pagando la
diferencia por SINPE. No se pudo registrar (solo existía «Devolver» del
gerente, que reembolsa todo, + una venta nueva por el total). Ahora, en Vender:
«↩ Cambio / devolución» → escanear lo que trae (o n.º de tiquete, WhatsApp,
cédula) → elegir la compra → entra en negativo al precio PAGADO → escanear lo
que se lleva → se cobra la diferencia. Docstring de `ventas/cambios.py`.
- Medio de pago nuevo **CAM** «Producto devuelto (cambio)»: la parte de la
  venta nueva pagada con lo devuelto. No es plata: no entra al arqueo
  (`esperado_por_medio` solo toma TAR/SIN), el Inicio la resta de «contado».
  Cuenta contable `cambios` (2402, pasivo puente): la devolución la acredita
  (`aplicado_cambio`) y la venta la debita; siempre queda en cero.
- `registrar_venta(credito_cambio=)`: paga hasta ese monto con CAM; el resto
  por el medio elegido (la venta queda MIX, o CAM si alcanzó). No se fía.
  Un cambio no da números del sorteo. La venta de un cambio no se anula
  (se devuelve).
- `registrar_devolucion`: `tipo_motivo` (TAL/GUS/DEF/OTR; «Otro» exige
  texto), `aplicar_a_cambio`, plazo `PLAZO_CAMBIOS_DIAS`=15 (fuera de plazo
  solo gerente), guarda `reembolso_efectivo`/`_bancos`/`rebajado_cxc`/
  `aplicado_cambio` y la `sesion_caja`. **Defectuoso**: no entra al kardex
  (`LineaDevolucion.a_inventario=False`) y su costo queda como costo de
  ventas (la pérdida). Fiado: primero baja la CxC (`valor_a_favor`). Una
  venta pagada con CAM que se devuelve por plata: la parte CAM sale por el
  medio de la compra ORIGINAL (efectivo/fiado → caja; lo demás → banco).
- Decisiones de Oscar: lo hace **cualquiera** (cajero también; «Devolver» del
  Historial también quedó para cajero); dinero de vuelta por el mismo medio;
  plazo 15 días. Control: `resumen_cierre` trae `devoluciones` (pantalla,
  tiquete de cierre, correo) y el correo del cierre sale también si se
  devolvió plata aunque calce (`caja.avisos.hay_que_avisar`).
- Comprobantes: el tiquete de la venta del cambio trae «DEVUELVE … ·
  DIFERENCIA PAGADA»; la devolución sola imprime `bytes_devolucion` (abre la
  gaveta si sale efectivo).
- API interna: `ventas:cambio_buscar` (GET ?q=) y `ventas:vender` con
  `devolucion: {factura_id, tipo_motivo, motivo, lineas}`; sin `lineas` es
  devolución sola. Pruebas: `ventas/test_cambios.py`.
- De paso: `#msg` del POS con `pointer-events:none` (aun invisible tapaba los
  botones Tarjeta/SINPE).

## Publicar en la página web (18/11/2026)

Pedido de Oscar: casilla por producto «Publicar en la página web» (marcada por
defecto). Desmarcada: se vende en caja y sigue en inventario, pero el sitio no
la muestra, no la encuentra, no abre su página ni la deja en el carrito.
- `Producto.publicar_web` (migración catalogo 0016, que desmarcó los NexGard y
  NexGard Spectra: SKU `VTM-NEXG…` / `VTM-NEXS…`).
- **Una sola puerta**: `catalogo.consultas.publicados_en_web(empresa)`. La usan
  todas las vistas de la API (lista, ficha → 404, disponibilidad, reservar,
  aviso, pedidos), `pedidos/por_confirmar.lineas_con_precio` (pedidos web y
  beneficios de campaña), `exportar_catalogo_web` y el catálogo para redes
  (`redes.productos`: el PDF y Facebook enlazan a la página del producto). La
  caja NO la usa. Una puerta nueva del sitio tiene que pasar por ahí y sumarse
  a `api/test_publicar_web.py`. El sitio (allpetcr-web) no cambió: el 404 de la
  ficha ya da «no encontrado» y el checkout recalcula con la lista del ERP.
- Se marca en Ajustes de inventario (y etiqueta «no en la web» en la lista) y
  en el admin (columna editable y filtro).
- Carga desde Excel: columna «Publicar en web» (Sí/No/vacío). Vacío = nuevo se
  publica, salvo prefijo de `PREFIJOS_SIN_WEB` (entra sin publicar y se avisa);
  existente queda igual. Sí/No explícito SÍ cambia un existente. Pruebas:
  `compras/test_carga_publicar_web.py`.
- **Página web y medicamentos (30/11/2026)**. Oscar: «se publicaron los
  Guardian que son medicamentos… necesito que sea más fácil». Docstring de
  `catalogo/web.py` = reglas. Pantalla `catalogo:web` (/precios/web/,
  gerente; tarjeta «Página web» en Administración → Herramientas y enlace en
  Ajustes): interruptor por producto (fetch, sin JS también), buscador,
  categoría, Se ven / No se ven, casillas para ocultar o mostrar varios. Arriba
  «Revisá»: lo que `parece_medicamento` y se ve (los `es_medicamento` ya
  marcados), «Ocultar de la web» o «Se queda en la web» (`web_revisado`).
  `Producto.web_revisado` / `web_nota` (migración catalogo 0018, que además
  OCULTÓ los medicamentos publicados con la regla copiada: nombre conocido o
  Salud + descripción de desparasitante/antipulgas/antidiarreico…). Verificado
  en allpetcr.com el 30/11: Guardian (HES-UN44-47), Frontline (VTM-9347-50),
  collares antipulgas, Uniplus, One, Neocan, Neowell; quedan para revisar el
  champú Mr Dog (Higiene) y suplementos. `Producto.save`: un medicamento NUEVO
  entra sin publicar (salvo `_web_decidido`, que usa la carga desde Excel con
  «Sí» escrito; vacío + medicamento → «no» con aviso). Pruebas:
  `catalogo/test_pagina_web.py`.

## La manada AllPetcr.com — clientes por QR (13/10/2026)

Pedido de Oscar: QR en la tienda → `www.allpetcr.com/manada?o=qr-tienda` →
registro con Google o con correo → cupón de bienvenida (hoy 10 %, primera
compra, un solo uso por persona) → opcional "Contanos de tu mascota", una vez.

- App `manada`: `Regalia` (la edita el gerente en el admin; UNA activa; cada
  cupón copia el % al emitirse), `PerfilManada` (OneToOne con `ventas.Cliente`:
  NO hay una segunda tabla de clientes), `Mascota`, `Cupon`.
- Un cupón por cliente: restricción en la base (`un_cupon_bienvenida_por_cliente`);
  se busca por `google_sub` y por correo para no duplicar personas.
- Se quema en `ventas.services.registrar_venta(cupon=...)`, con
  `select_for_update`, en la MISMA transacción que la venta. Gana el mayor
  entre el descuento del cajero y el del cupón (no se suman). El tope de 15 %
  del cajero no frena el cupón; el piso de costo sí. Anular la venta libera
  el cupón; una devolución parcial no.
- API (token del sitio): `manada/registro/`, `manada/mascotas/`, `manada/regalia/`.
  **Sin `verificado: true` la API NO devuelve el código ni la llave de
  mascotas**: van solo al correo, que es la verificación del registro por
  correo. `verificado` lo pone el sitio únicamente cuando Google confirmó el
  correo (`email_verified`).
- POS: casilla dorada «Cupón de la manada» (`ventas:cupon` revisa sin quemar).
- Correo: `manada/correo.py` + `templates/manada/correo_bienvenida.*`;
  `SITIO_WEB_URL` arma el enlace de mascotas.
- Pruebas: `manada/tests.py`.

**El cupón no rebaja el alimento (05/11/2026).** Oscar: el alimento tiene un
margen tan chico que el 10 % lo dejaba casi sin ganancia. Regla única en
`manada/exclusiones.py`: alimento = raíz "Alimento" o ficha seca/húmeda (los
snacks SÍ llevan cupón). `Regalia.excluye_alimentos` (en el admin) se copia al
`Cupon` al emitirse, junto con el texto + "(no aplica a alimentos)"; los
cupones anteriores quedaron en False y se respetan como se ofrecieron. Si la
compra fue solo de alimento, el cupón NO se gasta (y la venta igual queda a
nombre del cliente). POS: `alimento` en cada producto y `cuponAplica(p)`.
API `manada/regalia/` manda `excluye_alimentos`; la web lo dice junto al
porcentaje (barra, portada, /manada, checkout, términos). Pruebas:
`manada/test_sin_alimentos.py`.

**Sin correo ni contraseña (14/10/2026).** En la tienda mucha gente mayor no
se acordaba de su correo ni de su clave de Google. Ahora:
- Registro web: nombre + WhatsApp (correo opcional). El código sale en
  pantalla **si el cupón se acaba de crear**; si el número ya estaba, no se
  muestra el código de esa persona ("pedilo en caja con tu número").
- `registrar_miembro` busca por google_sub → correo → teléfono
  (`cliente_por_telefono`: últimos 8 dígitos, los de caja tienen guiones).
  A un miembro existente solo se le completan datos vacíos; sus preferencias
  solo cambian con Google.
- La casilla dorada del POS acepta el código **o el WhatsApp** (≥ 8 dígitos).
- Botón **🐾 Unir** en el POS (`ventas:manada_rapido`, origen CAJA): para
  quien no pudo escanear el QR; aplica el regalo en la misma venta. Exige la
  casilla "el cliente aceptó" (Ley 8968).

**Historial de compras y recordatorios (14/10/2026).** Pedido de Oscar: ver
qué compró cada cliente y cuándo, para avisarle que se le acaba la comida y
mandarle promociones de sus marcas. Aprobó el ejemplo `ejemplo_ficha_cliente.html`.
- **Reconocer (control cruzado)**: `manada/identificar.py` busca cédula →
  teléfono (últimos 8 dígitos) → correo. El NOMBRE nunca une: solo sugiere
  (`avisar_si_mismo_nombre`). Si dos datos apuntan a clientes distintos se
  queda con el primero y crea `PosibleDuplicado` (uno por par, nunca insiste
  si ya se decidió). `unir_clientes` mueve facturas, pedidos, CxC (+saldo),
  mascotas, y perfil/cupón si faltaban; el absorbido queda inactivo.
- **Caja**: la casilla dorada (`ventas:cupon`) acepta código, WhatsApp, cédula
  o correo. Si el cliente tiene regalo disponible lo aplica; si no, igual lo
  pone en el selector de cliente → la venta queda a su nombre. Decisión de
  Oscar: pedir WhatsApp o cédula en CADA compra. `cliente_rapido` también
  reconoce antes de crear.
- **Sitio**: `Pedido.cliente` (nuevo) se llena en `crear_pedido` con
  `cliente_para_pedido`; si no reconoce, crea el Cliente pero NO lo hace
  miembro (falta su consentimiento). Pendiente en `allpetcr-web`: casilla
  "Quiero unirme a la manada" en el pago.
- **Historial** (`manada/historial.py`): facturas EMI + pedidos no cancelados.
  "Se le acaba" = ritmo real (kilos si todos los productos dicen su contenido,
  si no unidades); misma `ficha_alimento` = mismo alimento aunque cambie la
  bolsa. Con una sola compra NO estima. Consumibles = raíz Alimento o Arena.
- **Pantallas** (gerente). Oscar: "todo lo que tenga que ver con clientes y
  sus mascotas en el acceso rápido de Manada", "simple, estilo Apple". El
  botón Manada del Inicio abre `manada:clientes`; NO hay tarjeta en Admin.
  Control segmentado (`_pestanas.html`): Clientes · Mascotas · Recordatorios
  · Promociones, y a la derecha "Exportar a Excel" (`manada:exportar`, con
  compras/total/marcas) y "Regalo de bienvenida" (admin de Regalia). Los
  duplicados salen como franja "Revisar ›" solo si hay pendientes. Migas
  `_migas.html`: Inicio (/) › Manada, nunca a /admin/. Encabezado dice
  "Manada" (`{% block seccion %}` en `admin/base_site.html`). En celular
  los `.seg` van en una sola franja deslizable. WhatsApp por enlace `wa.me`
  (decisión de Oscar: a mano desde el teléfono de la tienda, sin API paga).
  Solo quien tiene `acepta_promociones` lleva botón (Ley 8968).
- Pruebas: `manada/test_historial.py`. Las 3 pruebas de concurrencia de
  pedidos/facturación fallan en SQLite (sandbox): necesitan PostgreSQL.

**¿Cuánto le dura el saco? y «Avisar hoy» (10/12/2026).** Oscar: en cada
venta de alimento seco (bolsas y sacos; no latas ni húmedo) registrar cuánto le
dura, para recordarle ~3 días antes que se le acaba. Docstring de
`manada/duracion.py` = reglas. Decisiones de Oscar: en la caja se PREGUNTA y se
puede SALTAR; aviso = lista diaria con el WhatsApp ya escrito (un toque, sin
API paga); la línea de envío en compras > ₡20.000 queda FUERA hasta definirla.
- `manada.DuracionAlimento` (cliente, factura, producto, fecha, días 1-365;
  una por producto y venta) y `manada.AvisoAlimento` (constancia de que se le
  escribió: cliente + clave del alimento + fecha en que se acaba). Migración
  manada 0009.
- `es_saco`: raíz «Alimento» o ficha seco; fuera «Alimento húmedo», ficha
  húmedo y nombres con lata/pouch/sobre/húmedo. POS: `saco` en cada producto;
  al cobrar con cliente y saco en la venta sale `dlgDura` (15/21/30/45/60 u
  otro, propone lo que dijo la vez pasada de esa misma FÓRMULA vía
  `ventas:duracion_previa`); vale para ese cliente y esos sacos (`firmaDura`).
  `vender` recibe `duraciones` y las guarda DESPUÉS de la venta, fuera de su
  transacción (si falla, la venta ya cobrada no se cae; se loguea).
- `historial.consumibles(declarados=)`: lo que dijo en la ÚLTIMA compra manda
  sobre el ritmo y sirve desde la primera compra (`dias_declarados`).
- `manada:avisar` (pestaña «Avisar hoy», primera): se le acaba en ≤ 3 días
  (`DIAS_ANTES`), con permiso (Ley 8968) y WhatsApp, y sin aviso por esa fecha.
  «Enviar» = POST `manada:avisado` → anota `AvisoAlimento` y redirige a wa.me
  (el enlace se rearma en el servidor); «Ya avisados hoy» con quién y hora.
  Mensaje: «…en unos 3 días se le acaba su X. ¿Se lo apartamos? Puede pasar por
  él a la tienda o se lo enviamos.» Inicio (gerente): franja verde «Hoy hay que
  avisarle a N clientes» (`cuantos_avisar_hoy`, caché 10 min, se borra al
  enviar). Correo `reporte_diario`: sección con la lista del día. Lo corre
  `tarea_diaria.sh` (10/12/2026) en el trabajo `respaldo-diario` de
  DigitalOcean, 3:00 hora CR, después del respaldo. **Ojo: el 10/12/2026
  producción NO tenía servicio de correo** (ni `RESEND_API_KEY` ni
  `EMAIL_HOST_PASSWORD`, ni `REPORTE_DIARIO_DESTINATARIOS`): Django usa el
  backend de consola y ningún correo sale (tampoco el aviso de cierre de caja
  ni el de bienvenida). Falta que Oscar abra Resend (TIQ-06) y cargar esas
  variables en el servicio web Y en el trabajo (o a nivel de app). Ojo: en las pantallas de Manada el nombre
  `pendientes` ya es la cuenta de duplicados de `_pestanas.html`.
- **Antes que el cliente (11/12/2026).** Oscar: «hay clientes que no quieren
  dar datos y por ende no me da la opción». Ahora `faltaDuracion` va ANTES de
  `faltaCliente` (en `cobrar`, `pedirEfectivo` y `pedirMixto`) y no exige
  cliente. La ventanita es una oferta: «¿Le avisamos cuando se le acabe?» →
  días + «Su WhatsApp para el aviso» (+ nombre opcional si no hay cliente) →
  «Avisarle y cobrar» llama `ventas:aviso_alimento` → `duracion.activar_avisos`
  (reconoce por teléfono o crea «Cliente sin nombre (8888-8888)»; con cliente
  elegido le pone ese número salvo que sea de OTRO cliente). Permiso propio
  `Cliente.acepta_avisos_alimento` / `avisos_alimento_en` (migración ventas
  0015), aparte de `acepta_promociones` (Ley 8968): no lo hace miembro ni le
  da cupón. `historial.puede_avisarle` = promociones O aviso (Avisar hoy,
  Recordatorios y la ficha). «No quiere aviso» sigue a «¿A nombre de quién?».
  Si ya tiene permiso, solo confirma «✓ Le avisamos al …» (`duracion_previa`
  manda `avisa` y `telefono`). Lo contestado viaja con la venta en espera
  (`dura` en `nuevaVenta`). Saludo sin nombre: «Hola, ¿cómo está?».
- **Avisar hoy = solo sacos (11/12/2026).** Oscar, con la lista en producción:
  «eran recordatorios viejos pero de alimentos húmedos». `avisar_hoy` heredaba
  todo Recordatorios (latas, pouches, arena, y lo vencido hasta 45 días). Ahora
  filtra con `duracion.producto_es_saco` y saca lo que se acabó hace más de
  `DIAS_VENCIDO_AVISO` = 7 días. Recordatorios sigue igual (todo).
- **Según sus compras (11/12/2026).** Oscar: «llevar un control de cada cuánto
  compra el cliente y automatizarlo». `duracion.segun_compras`: desde la 2.ª
  compra, lo que se llevó antes ÷ días hasta HOY = lo que come por día; el saco
  de hoy ÷ eso = días (en kilos si todas las bolsas lo dicen; misma fórmula =
  mismo alimento). `duracion_previa` lo manda como `segun_compras` y la caja lo
  propone YA MARCADO («Según sus compras, le dura unos N días»), por encima de
  lo que dijo la vez pasada. Es propuesta: si compró en otro lado, sale de más.
- Pruebas: `manada/test_duracion.py` (`AvisoSinDarDatos`, `AvisarHoySoloSacos`,
  `SegunSusCompras`).

## Cierre de caja contando billetes y monedas (14/10/2026)

Pedido de Oscar: en el cierre, anotar cuántos billetes y monedas hay de cada
denominación y que el sistema vaya sumando.

- Denominaciones en `caja/denominaciones.py` (ÚNICA lista; fuente BCCR,
  revisada el 14/10/2026): billetes 20.000/10.000/5.000/2.000/1.000 y monedas
  500/100/50/25/10. Sin el billete de ₡50.000 ni la moneda de ₡5 (fuera de
  circulación). Si el BCCR cambia algo, se cambia solo esa lista.
- `CerrarCajaForm` arma campos `den_<valor>`; vacío = 0. El total lo calcula el
  SERVIDOR (`cerrar_caja(conteo=...)`); lo que sume el navegador es solo para
  verlo. Se guarda el desglose en `SesionCaja.conteo_efectivo` (JSON) y se ve
  en el admin. Los cierres viejos quedan con `null`.
- Sigue siendo arqueo ciego: el total contado se ve; lo esperado, solo al cerrar.
- Pantalla: − número + por fila, subtotal, total fijo arriba de la tarjeta;
  Enter pasa a la siguiente casilla (no cierra). Pruebas en
  `caja/test_conteo_billetes.py`.

**Apertura y cierre a la vista (17/10/2026).** Al abrir caja se ve "Así se
cerró la caja anterior" (`_cierre_anterior.html`: apertura, ventas, redondeos,
esperado, contado, diferencia, datáfono/SINPE y billetes) con
`caja.services.ultimo_cierre`. Al cerrar se ve "Así se abrió esta caja" y lo
que contó el cierre anterior, con un aviso si no calzan (puede ser un depósito:
el texto no acusa). Lo esperado de ESTA caja sigue oculto (conteo ciego).

## Cierre que compara todo, pide explicación, avisa e imprime (02/11/2026)

Pedido de Oscar: al cerrar, comparar con lo que se abrió y con lo vendido;
todo debe calzar y, si no, avisar en qué medio y de cuánto, permitir
justificarlo ("iba a pagar con tarjeta y al final hizo un SINPE") e imprimir
en la térmica un resumen del día.
- Datáfono y SINPE ahora son OBLIGATORIOS en el cierre (0 si no hubo).
- Cierre en dos pasos (`caja.views.cerrar`): conteo ciego → si todo calza
  (`CIERRE_TOLERANCIA`, por defecto 0) cierra ya. Si no, pantalla
  `cerrar_diferencias.html` con esperado/contado/diferencia por medio y, por
  cada medio malo, motivo (`DiferenciaCaja.Motivo`) + qué pasó. Si dos medios
  se compensan, `services.sugerir_cruce` deja escrito el cruce para confirmar.
  "Volver a contar" se puede, pero el conteo anterior queda en
  `SesionCaja.conteos_previos`. Entre pasos el conteo viaja FIRMADO
  (`django.core.signing`, 3 h) y no se guarda nada; si entra una venta entre
  medio, las diferencias se recalculan y se vuelven a mostrar.
- `cerrar_caja(justificaciones=...)`: con el parámetro, ningún medio malo
  cierra sin explicación. Siempre crea `DiferenciaCaja` (una por medio malo).
- Lo esperado de tarjeta/SINPE ahora suma los abonos de fiado cobrados por
  esos medios mientras la caja estuvo abierta (antes daba sobrante falso).
  No suma reembolsos de devoluciones por datáfono (se explican si pasan).
- Aviso: `caja/avisos.py`, por correo en `on_commit`, a
  `CIERRE_AVISO_DESTINATARIOS` → `REPORTE_DIARIO_DESTINATARIOS` → superusuarios
  con correo. Si falla, el cierre queda igual y se anota en
  `SesionCaja.aviso_diferencia`.
- Tiquete: `impresion/cierre.py` (arma) + `servicio.imprimir_cierre` (tipo
  `cierre` en la cola; el agente no cambia, no hay que rearmar el .exe). Los
  números salen de `caja/resumen.resumen_cierre`, el MISMO que usa el correo.
  Sale solo al cerrar (`CIERRE_TIQUETE_AUTOMATICO`) y se reimprime desde
  "Así se cerró la caja anterior" en Abrir caja.
- Pruebas: `caja/test_cierre_justificado.py`.

**Retiros para depositar y cambio de medio de pago (02/11/2026).** Oscar:
"a la caja le vamos a estar sacando para mantener menos de unos 50-60 mil;
hoy le saqué 50.000 en billetes de 20 y 10 que se depositarán al BN otro día".
- `caja.RetiroCaja` + `caja/retiros.py`. Pantalla `caja:retiro` (solo
  GERENTE; enlace "Sacar efectivo" en el POS): se cuentan los billetes que se
  sacan → MovimientoCaja tipo RET negativo (el cierre ya lo descuenta) +
  comprobante impreso que ABRE la gaveta (`impresion/cierre.bytes_retiro`).
  Queda "por depositar"; en la misma pantalla se marca depositado con fecha y
  comprobante → asiento DEP Bancos contra Caja general. El retiro no lleva
  asiento (sigue siendo Caja). No se puede sacar más de lo esperado.
- **Sin FK a MovimientoCaja** (tabla de solo agregar en PostgreSQL, ver
  `endurecer_documentos`): se enlazan por la referencia `RET-<id>`.
- Al cerrar con faltante de efectivo, el GERENTE ve "¿Sacaste efectivo para
  depositar?" y lo registra ahí (el cajero no: taparía faltantes).
- `ventas.CambioMedioPago` + `ventas/medio_pago.py`: EFE/TAR/SIN entre sí,
  solo con la caja de la venta abierta, sin devoluciones ni comprobante
  electrónico, con motivo. Con efectivo de por medio: MovimientoCaja COR y
  asiento COR Caja↔Bancos; TAR↔SIN sin asiento (las dos son Bancos). Pantalla
  `ventas:cambiar_medio` (cajero y gerente) desde el Historial y desde
  "¿Pagó con otro medio?" en la última venta del POS. En el cierre, si dos
  medios se compensan, se listan las ventas de ese monto con "Pasarla a …".
- Resumen/tiquete/correo del cierre muestran retiros y cambios de medio.
- Pruebas: `caja/test_retiros_y_medio.py`.

## Promociones con precio tachado (04/11/2026)

Pedido de Oscar: escanear productos con la pistola, ponerles un descuento y que
en el ERP y la web se vean con el precio tachado y "40 % OFF". Decisiones de
Oscar (sobre recomendación): % de lista con excepción por producto; fecha de
fin obligatoria (MEIC); NO se suma al cupón ni al cajero (gana el mayor); bajo
costo solo marcado por gerente; precio de oferta redondeado HACIA ABAJO a
precio bonito (`precios_bonitos.bonito_hacia_abajo`).
- Modelos `catalogo.Promocion` (BOR/ACT/TER; "Programada/Vigente/Vencida" sale
  de las fechas) y `PromocionProducto` (% propio, `permitir_bajo_costo`).
  `LineaVenta.promocion` dice qué promo puso el descuento.
- TODO el cálculo en `catalogo/promociones.py` (`vigentes`, `oferta_de`,
  `precio_vigente`, `fila`, `activar`, `terminar`, `sugeridos`, `resultados`).
  Lo usan `registrar_venta` (aplica sola; empate = promoción; si la promo le
  gana al cupón en todas las líneas, el cupón NO se quema), `crear_pedido`,
  la API y el POS. El precio normal nunca se toca.
- API: con oferta, `precio_venta` = precio de OFERTA y `precio_antes` = normal
  + `oferta` {pct, nombre, hasta, en_ofertas}. Así carrito/checkout del sitio
  cobran lo mismo que la caja sin cambios. No se publica el stock.
- Pantallas (gerente): `catalogo:promociones` y `catalogo:promocion`
  (/precios/promociones/<id>/): escaneo por fetch (responde la tabla armada),
  % por fila, avisos (bajo costo con máximo sin perder, precio subido en 30
  días por `CambioPrecio`, otra promo cruzada), sugeridos, "Cómo le fue",
  etiquetas de oferta (`impresion/etiqueta.imagen_etiqueta_oferta`, con barras
  y vigencia) y lista de etiquetas a quitar al terminar. **Etiquetas APAGADAS**
  (Oscar, 04/11: no quiere reetiquetar todo): `PROMO_ETIQUETAS=1` las vuelve a
  mostrar; sin eso no hay botones ni lista de "quitar" y la acción se rechaza.
- **Buscar por nombre** (09/11/2026; un Special Care con el código de barras sin
  registrar no se podía agregar): en el mismo campo del escáner, al escribir
  ≥2 letras sale una lista con foto, nombre, SKU, precio y existencia
  (`catalogo:promocion_buscar`, `palabras_clave.filtrar`, máx. 12) y se agrega
  con un clic (`accion=agregar_id`). Solo números largos = pistola, no busca.
  Enter con un nombre («special») tampoco da error: `agregar` devuelve la lista
  (`resultados`) para elegir; un 500 se muestra como tal, no como «sesión vencida».
- POS: tarjeta con -% y tachado; línea "🔥 Promo −40 % · aplicado solo"
  (`ganaLaPromo` en pos.html = misma regla del servidor). Tiquete: renglón con
  el nombre de la promo y "Usted ahorró".
- allpetcr-web: `lib/ofertas.ts` (enOferta, resumen, fechas CR), tarjeta,
  ficha (ahorro, vigencia, `CuentaRegresiva`), barra móvil, carrito, franja
  naranja arriba (NavBar `ofertas`), sección "Ofertas" del menú y filtro
  `/catalogo?ofertas=1`. Copia de 60 s: la web cambia a lo sumo 1 min después.
- Pruebas: `catalogo/test_promociones.py`; web `lib/ofertas.test.ts`.

## Encargo v3, fase 1 «Medir» (05/11/2026)

Objetivo de Oscar: más clientes nuevos que vuelvan por el alimento, sin regalar
margen ni inmovilizar plata. Una fase a la vez; esta es la 1.
- **Cliente en cada venta.** `FacturaVenta.sin_cliente` (NQ «No quiso dar
  datos» / SP «No se le preguntó»). El POS, al cobrar sin cliente, abre
  `dlgQuien` (WhatsApp o cédula → `ventas:cupon`; «Es cliente nuevo» → 🐾 Unir
  y sigue el cobro; «No quiso dar datos»). Si una venta llega sin cliente ni
  razón, `registrar_venta` pone SP: no se rechaza (no rompe otras vías) pero
  se ve en el tablero quién no pregunta.
- **¿Cómo nos conoció?** `Cliente.como_nos_conocio` (MAP/INS/PAS/REC/WEB/OTR),
  un toque en «＋ Cliente» y en 🐾 Unir; solo se llena si estaba vacío.
- **Tablero** `core:tablero` (/como-vamos/, gerente, botón en el Inicio):
  cálculo en `core/tablero.py` (docstring = definiciones). Metas en
  `core.MetaNegocio` (admin: gastos fijos ₡855.000, días abiertos «012345»,
  meta 80 %, margen de respaldo 25 %). Punto de equilibrio con el margen de
  30 días. Listas de compras programadas y prospectos: fases 2 y 3.
- **Control antes de comprar** `compras/control.py`: aviso (no bloqueo) en
  Recibir mercadería y en la carga desde Excel si nunca se vendió (con
  historia), no se vende hace 30 días o hay > 3 meses de inventario.
- **Reposición**: ventana 30 días (antes 60) y sin ventas NO se sugiere
  comprar. Desde el 26/11 vive en `inventario/reponer.py`.
- Tiquete: vigencia + «o hasta agotar existencias» de cada promo y «No aplica
  a alimentos» del cupón (Ley 7472). Pruebas: `core/test_tablero.py`.

## Catálogo para redes (06/11/2026)

Pedido de Oscar: carpeta con las fotos de los productos para un catálogo PDF,
Facebook y WhatsApp. Diseño aprobado ese día (propuesta con imágenes).
- `catalogo:redes` (/precios/catalogo-redes/, gerente; Administración →
  Herramientas): filtros (con existencia, con precio, solo promociones,
  categoría) → «Armar el paquete». Se arma en un HILO (`PaqueteRedes`, la
  pantalla pregunta cada 3 s): con ~750 productos son minutos y gunicorn corta
  a los 120 s. Un paquete «armando» sin señal de vida (`senal_en`) por 10 min
  se da por perdido (reinicio del servidor, p. ej. al publicar cambios). Se guardan los últimos 5 en el almacén
  (`catalogos_redes/`). En pruebas `CATALOGO_REDES_EN_HILO=False`.
  Cada paquete tiene «Eliminar» (`redes_borrar`, POST, gerente; 09/11/2026):
  borra el .zip del almacén y el registro; uno «armando» no se toca.
- `catalogo/redes.py` arma el .zip: PDF completo + uno por categoría y
  mascota (reportlab; el servidor no tiene navegador), fotos limpias
  1080×1080 (recorta el blanco sobrante), tarjetas con precio (o promoción:
  naranja, −X %, tachado y vigencia), `catalogo_facebook.csv` (precio
  «5190.00 CRC», sale_price con fechas), `lista_whatsapp.xlsx`, `LEAME.txt`.
  Sin foto no entra. Fuentes y logos en `catalogo/redes_recursos/`: Poppins NO
  trae el signo ₡; se dibuja con DejaVu (`_dibujar_precio`, `_precio_pdf`).
- Nueva dependencia: `reportlab`. Pruebas: `catalogo/test_redes.py`.

**Publicaciones con ficha técnica (09/11/2026).** Prototipo aprobado por Oscar
con Gosbi Exclusive Grain Free Adult Medium Fish. `catalogo/publicacion.py`
(Pillow) dibuja UNA imagen 1080×1350 que sirve para todas las redes (Oscar
descartó la de estados 9:16 el mismo día): fondo blanco cálido, foto original,
logo y «Precio al <fecha>». Tres protagonistas (pedido de Oscar): producto
(foto y nombre grandes), cantidad («3 kg» casi tan grande como el precio, con
«Bolsa de» chico en dorado) y precio (azul del logo #092E5E; naranja y tachado
si hay promoción vigente), lado a lado abajo. La información de apoyo va más
chica y en gris oscuro.
- Con ficha publicable (verificada/parcial): marca · línea, fórmula, para
  quién, 4 primeros ingredientes en el orden declarado con su % (sin el
  detalle entre paréntesis; patata→papa, boniato→camote; las fichas de EE. UU.
  vienen en inglés y se traducen con `TRADUCCION`, ingrediente completo, sin
  tocar la ficha: si una ficha nueva trae uno sin traducir, falla
  `test_ninguna_ficha_del_repositorio_sale_en_ingles`), proteína, grasa,
  «Cereales: Sin» SOLO si declara `libre_granos`, y hasta 2 beneficios
  (Oscar quiso los dos de Gosbi: piel/pelaje y articulaciones). Si no cabe,
  quita ingredientes y luego un beneficio; nunca se sale (prueba).
- Sin ficha (y todo lo que no es alimento): foto, nombre, peso/presentación y
  precio. Oscar: «igual publicalo, solo que sin la información».
- REEMPLAZÓ a la tarjeta 1080×1080: el paquete trae
  `Para_estados_y_publicaciones/<Categoría>/` con la imagen 1080×1350.
- Pestaña «Publicaciones de alimentos» (`catalogo:redes_alimentos`, gerente):
  buscar (búsqueda inteligente), elegir hasta 24 SKUs, vista previa dibujada al
  vuelo (`redes_alimentos_imagen`, no se guarda), elegir beneficios, aprobar y
  bajar un .zip de JPG (una imagen por producto). Cada vista previa lleva una huella (precio, promo,
  ficha, foto): si cambió al descargar, se marca «Desactualizada» y no baja.
- Solo lee: no cambia precios, inventario ni fichas. Pruebas:
  `catalogo/test_publicacion.py`.

## Redondeo del total en el POS (17/10/2026)

Caso real: ₡13.554 en efectivo, sin vuelto, se cobró ₡13.500 y el cierre quedó
con diferencia. Ahora "Redondear el total" (bajo el total) o el atajo "Dejar en
₡13.500" del cobro en efectivo.
- `registrar_venta(redondeo=)`: colones enteros, se reparte entre las líneas
  cobradas como descuento (`_aplicar_redondeo`, proporcional, sobrante a la
  más grande; IVA recalculado; piso de costo aplica). Queda en
  `FacturaVenta.redondeo` y `LineaVenta.redondeo` (ya incluido en `descuento`
  y `descuento_monto`: así lo pide la FE). Tiquete y factura muestran
  "Descuentos" sin el redondeo y un renglón "Redondeo".
- Topes: cajero ₡500 (`REDONDEO_MAXIMO_CAJERO`), gerente ₡1.000. Para más, es
  un descuento en el producto. Solo hacia abajo.
- En el POS el redondeo es de cada venta (también en espera) y se quita solo si
  la venta cambia (`redondeo.base`). Pruebas: `ventas/test_redondeo.py`,
  `caja/test_apertura_y_cierre.py`.

## Descuento por precio final y en números enteros (13/10/2026)

Pedido de Oscar: los decimales en el % eran imposibles de teclear, y quería
poner "lo dejo en ₡2.000" en vez de adivinar el %.

- POS: cada línea tiene **Descuento [ ] %** (entero; "12,6" se vuelve 13) y
  **o precio ₡[ ]** (precio final por unidad). Escribir uno borra el otro.
- `registrar_venta` acepta `precio_final` por línea: el descuento es exacto
  (`bruto − precio_final × cantidad`) y el % se guarda con decimales solo como
  registro (14,89 %). Tope del cajero (15 %) y piso de costo se aplican sobre ese %.
- Con %, el descuento se redondea a **colón entero** (`ROUND_HALF_UP`); el JS
  del POS hace lo mismo (`Math.round`). Nada de ₡2.044,50.
- Cupón vs. precio final: gana el que dé más descuento; no se suman.
- Pruebas: `ventas/test_precio_final.py`.

## Tareas del día (23/11/2026)

Pedido de Oscar: la lista de tareas del plan de mercadeo de Navidad (antes en
una página de Claude que solo él podía marcar) vive en el ERP, porque él y
Francisco usan computadoras distintas y los dos entran con su usuario.
- App `tareas`, pantalla `tareas:dia` (/tareas/, botón «Tareas» en el Inicio).
  La ven gerente y cajero (`rol_requerido(GERENTE, CAJERO)`).
- Modelos: `Tarea` (lo que se marca: puntual del plan, agregada a mano o
  ejemplar de una rutina; guarda `marcada_por`/`marcada_en`, que pone el
  sistema), `Rutina` (plantilla de lunes a sábado), `Plan` + `Semana` + `Dia`
  (contexto: meta de la semana, tema de historias, lo que prepara Claude,
  cuenta regresiva del sorteo). `Responsable` = Oscar / Francisco / Los dos
  (texto fijo, no usuario: la tarea es de una persona del negocio aunque la
  marque otra).
- Reglas SOLO en `tareas/servicios.py` (docstring = definiciones).
  `asegurar_rutinas` crea la tarea de rutina de cada día la primera vez que se
  mira ese día o un resumen que lo incluye (una por día: restricción única
  rutina+fecha y `ignore_conflicts`); nada en tienda cerrada, fuera de la
  vigencia de la rutina ni a más de 45 días. «Quedaron pendientes» = lo
  puntual sin marcar de los últimos 30 días; la rutina no entra.
- Solo se borra lo agregado a mano (`a_mano`); lo del plan se marca «No se
  hizo». Cambiar una rutina en el admin actualiza sus tareas de hoy en
  adelante que nadie marcó (`refrescar_rutina`); lo pasado no se toca.
- Marcar funciona sin JavaScript (formulario que vuelve a `#t-<id>`);
  `static/js/tareas.js` lo manda en segundo plano (cabecera
  `X-Requested-With: fetch` → JSON) y, si falla, manda el formulario normal.
  Sin `onclick=` ni `<script>` en la plantilla (CSP estricta pendiente).
- El plan se cargó con la migración `tareas/0002` desde
  `tareas/plan_navidad_2026.py` (foto del 23/11): 32 días, 99 tareas, 8
  rutinas vigentes del 23/11 al 24/12. Correcciones del plan: desde el admin.
- **Enero:** las rutinas vencen el 24/12 (hablan del sorteo). Para seguir con
  una rutina de tienda hay que crear las nuevas en el admin (o un plan nuevo).
- Pruebas: `tareas/tests.py`; `tareas` está en `core/test_arquitectura.APPS`.

## Catálogo de WhatsApp por Meta (24/11/2026)

Pedido de Oscar: todo el catálogo en WhatsApp Business, no solo 20 productos.
A mano no da (~850 productos, ~30 h, y cada precio a corregir uno por uno), así
que WhatsApp muestra un catálogo de Meta «conectado» (función oficial de la
app: Herramientas → Catálogo → Ajustes del catálogo → Conectar catálogo; pide
la página de Facebook vinculada al WhatsApp; Meta actualiza en ≤ 24 h).
- `CatalogoMeta` (uno por empresa): la clave del enlace, `activo`, la línea
  de entrega editable, `ultima_lectura`/`lecturas` (solo cuentan las
  anónimas, o sea las de Meta).
- `catalogo:feed_meta` (/precios/meta/<clave>.csv): PÚBLICO a propósito
  (Meta no inicia sesión); la clave es la protección. Solo GET/HEAD.
- `catalogo:redes_whatsapp` (/precios/catalogo-redes/whatsapp/, gerente):
  copiar el enlace, ver si Meta ya leyó, cuántos entran, los primeros 6 como
  quedan, editar la línea de entrega y cambiar la clave si se filtra.
- `catalogo/meta.py`: entra lo mismo que en `redes.productos` (publicado, con
  precio y foto) INCLUIDOS los agotados como «out of stock» (si salieran del
  archivo, Meta los borra y los vuelve a revisar al regresar). Fuera: raíz
  «Salud y cuidado», «Dietas veterinarias» y nombres de antiparasitarios o
  medicamentos (`PATRON_FUERA`, «pulgas?\b» para no sacar «30 pulgadas»):
  la política de comercio de WhatsApp no permite medicamentos.
- La descripción = la de la ficha + el cierre de la muestra que aprobó Oscar:
  línea de entrega, envío gratis y números del sorteo SACADOS DE LA CAMPAÑA
  VIGENTE (`campanas/reglas.vigente`, `da_envio_gratis`, `acepta`, umbral
  «más de», zonas, fechas), fecha de fin de la oferta y «Precio con IVA».
  Cuando la campaña deja de darlos, las líneas desaparecen solas.
- Decisión de Oscar (24/11/2026): el envío gratis de más de ₡20.000 vale
  también para pedidos por WhatsApp (la campaña dice «pedidos web»).
- Título = nombre de la web + « · especie» si el nombre no la dice. Enlace
  con `?o=whatsapp-catalogo`: desde el 24/11/2026 la web lee `?o=` en todas
  las páginas (antes solo en /navidad; ver allpetcr-web/lib/origenCampana.ts)
  y el pedido llega al ERP con ese `origen_visita`, igual que la inscripción.

## Reglas del proyecto

**Los comentarios explican el *porqué*, no el *qué*.** Es la característica
mejor valorada del código en las dos auditorías (9/10 en documentación).
Mantenela: es lo primero que se pierde cuando hay prisa.

**Todo en español**, incluidos nombres de variables, funciones y mensajes.

**Las reglas de arquitectura se verifican solas** en `core/test_arquitectura.py`:
resolución de empresa vía `core/tenancy.py`, consultas de producto filtradas
por empresa, sin `except: pass` mudos, señales de auditoría conectadas por
`sender`. Si agregás una regla, agregá su prueba — una regla que no se
verifica se rompe en tres meses.

**No se edita el stock ni el costo a mano.** La fuente de verdad es el kardex
(`inventario.MovimientoInventario`); `stock_actual` y `costo_promedio` son
denormalizados. `manage.py reconciliar` verifica que cuadren.

**Al optimizar, demostrá equivalencia.** El patrón está en
`core/test_equivalencia_dashboard.py` y `core/test_equivalencia_reportes.py`:
se calcula el resultado por el método viejo y se exige que coincida.

## Cómo trabaja Oscar

Prefiere que se le desafíen las ideas antes que se le den la razón. Espera que
se distinga lo verificado de lo inferido, que se digan los límites de cada
medición, y que si falta un dato se pida en vez de suponerlo. Si una
recomendación de una auditoría o de un informe parece exagerada o mal
fundamentada, decilo con la evidencia — ya pasó con el hallazgo PERF-02.

## Pendientes que dependen del negocio, no del código

1. Programar `manage.py reconciliar` semanalmente en el Programador de tareas.
2. Sacar los respaldos de OneDrive (`ALLPETCR_RESPALDOS`) y probar una
   restauración completa.
3. Decidir sobre monitoreo en producción (Sentry u otro).
4. ~~Confirmar si el plan sigue siendo pasar a régimen tradicional~~ —
   resuelto el 20/09/2026: la empresa ES tradicional desde el día 1.
5. Descargar el Anexo de Estructuras v4.4 y los XSD oficiales de Hacienda,
   y tramitar la llave `.p12` — sin eso, `facturacion_electronica` no
   puede generar ni firmar XML de verdad. Detalle exacto de qué bajar y
   dónde ponerlo en `REPORTE-NOCHE.md`.
6. Decidir cómo el sitio público va a llegar hasta la API del ERP (que
   "corre solo en local"): VPS, túnel, o algo intermedio.
7. Elegir pasarela de pago cuando corresponda — el checkout del sitio y el
   webhook de confirmación ya están construidos y probados, solo faltan
   las credenciales reales de un proveedor.

La cédula jurídica real (`3-102-969361`) ya se confirmó y está cargada en
`Empresa.identificacion`.

Ver `HALLAZGOS.md` para la lista completa y las variables de entorno nuevas.
