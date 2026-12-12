"""Completar el catálogo: productos a los que les falta mascota, categoría o
descripción (20/09/2026).

POR QUÉ EXISTE
--------------
La carga de la compra del 19/09 dejó productos con datos incompletos: el
Excel del proveedor traía la mascota vacía en 71 filas y la descripción
vacía en 80, y dos productos quedaron sin categoría a propósito. No es un
detalle cosmético:

- **Sin mascota** el producto no aparece en los menús "Perros" y "Gatos"
  del sitio. El sitio compara el texto EXACTO (`allpetcr-web/lib/
  navegacion.ts::ESPECIES`): "Perro", "Gato" o "Perro y gato". Un "perros"
  o un "Ambos" escrito a mano es tan invisible como un campo vacío, y por
  eso esta pantalla también marca como pendiente cualquier valor que no
  sea uno de la lista.
- **Sin categoría** no cae en ninguna rama del menú.
- **Sin descripción** la ficha del producto sale vacía.

Y va a volver a pasar con cada compra nueva. Por eso es una pantalla del
ERP y no un script de una sola vez: la usa quien esté en la tienda (o
Francisco desde donde esté) sin contraseñas de base de datos ni `.bat`.

DOS FORMAS DE LLENAR
--------------------
1. En pantalla, producto por producto.
2. Por Excel: se descargan los pendientes, se llenan (a mano o con ayuda)
   y se suben. Antes de aplicar, el ERP muestra CADA cambio —valor de antes
   y valor nuevo— y nada se guarda hasta que el gerente confirma.

LA REGLA QUE NO SE NEGOCIA: UNA CELDA VACÍA NUNCA BORRA
-------------------------------------------------------
Es la misma regla de `cargar_compra_19_09`: si el Excel o el formulario
traen un campo vacío, se deja lo que había. Borrar datos hechos a mano por
una celda que alguien no llenó es el error que no se nota hasta que un
cliente no encuentra el producto. Para borrar de verdad está el admin.

Los cambios quedan en la bitácora de auditoría sin hacer nada especial:
`catalogo.producto` está en `core.signals.AUDITED`.

RECLASIFICAR CON CATEGORÍAS NUEVAS (12/12/2026)
-----------------------------------------------
Oscar mandó «Reclasificacion_productos_AllPet_12-12.xlsx»: hoja
«Reclasificación» (SKU, Categoría actual, Categoría nueva, Mascota actual,
Mascota nueva, Nota) y hoja «Categorías nuevas» (crear categoría principal,
crear subcategoría, cambiar nombre «A» → «B»). El mismo «subir → revisar →
confirmar» lo acepta:
- Se prefieren las columnas «… nueva»; «(se queda)» = no tocar la categoría.
- Una fila con la mascota «¿?» NO se toca entera (la revisa una persona): sale
  en la vista previa como «para revisar».
- Las categorías se crean y se renombran ANTES de mover productos, en la
  misma confirmación. Un producto puede ir a una categoría que todavía no
  existe si la hoja la crea (viaja como `categoria_ruta` y se resuelve al
  aplicar), o al nombre nuevo de una que se renombra.
"""
import re
import unicodedata
from dataclasses import dataclass, field
from io import BytesIO

from django.db import transaction
from django.db.models import Q

from .consultas import productos_visibles
from .models import Categoria, Producto

# Valores válidos, en el orden en que aparecen en la lista desplegable.
# Los tres primeros son los que entiende el menú del sitio; los otros
# existen en el modelo para lo que no es de perro ni de gato.
MASCOTAS = ["Perro", "Gato", "Perro y gato", "Peces", "Tortugas", "Otros"]

# Variantes que la gente escribe de verdad → valor oficial. Se compara sin
# mayúsculas ni tildes ni espacios de más.
_SINONIMOS = {
    "perro": "Perro", "perros": "Perro", "canino": "Perro", "caninos": "Perro",
    "gato": "Gato", "gatos": "Gato", "felino": "Gato", "felinos": "Gato",
    "perro y gato": "Perro y gato", "perros y gatos": "Perro y gato",
    "perro/gato": "Perro y gato", "perro gato": "Perro y gato",
    "ambos": "Perro y gato", "gato y perro": "Perro y gato",
    "perro-gato": "Perro y gato",
    "pez": "Peces", "peces": "Peces",
    "tortuga": "Tortugas", "tortugas": "Tortugas",
    "otro": "Otros", "otros": "Otros",
}

CAMPOS = ("mascota", "categoria", "descripcion")
ETIQUETA_CAMPO = {"mascota": "Mascota", "categoria": "Categoría", "descripcion": "Descripción"}
HOJA_PRODUCTOS = "Productos"
HOJA_OPCIONES = "Opciones"
SEPARADOR = " › "


def _plano(texto) -> str:
    texto = " ".join(str(texto or "").split()).lower()
    return "".join(c for c in unicodedata.normalize("NFD", texto) if unicodedata.category(c) != "Mn")


def normalizar_mascota(valor) -> str | None:
    """Valor oficial para lo que escribió alguien, o None si no se reconoce."""
    return _SINONIMOS.get(_plano(valor))


def etiqueta_categoria(cat) -> str:
    if cat is None:
        return ""
    return f"{cat.padre.nombre}{SEPARADOR}{cat.nombre}" if cat.padre_id else cat.nombre


def opciones_categoria():
    """[(id, etiqueta)] ordenado como el menú: raíz y debajo sus hijas."""
    todas = list(Categoria.objects.select_related("padre"))
    raices = [c for c in todas if c.padre_id is None]
    salida = []
    for r in raices:  # ya vienen por (orden, nombre)
        salida.append((r.id, r.nombre))
        salida.extend((h.id, etiqueta_categoria(h)) for h in todas if h.padre_id == r.id)
    return salida


def buscar_categoria(texto):
    """Categoria por su etiqueta ("Juguetes › Pelotas") o por su nombre solo.

    `Categoria.nombre` es único, así que el último tramo alcanza para
    identificarla; si además trae la raíz, se exige que calce, para no
    aceptar en silencio una subcategoría colgada de otra rama."""
    partes = [p.strip() for p in str(texto or "").replace(">", "›").split("›") if p.strip()]
    if not partes:
        return None
    por_nombre = {_plano(c.nombre): c for c in Categoria.objects.select_related("padre")}
    cat = por_nombre.get(_plano(partes[-1]))
    if cat is None:
        return None
    if len(partes) > 1 and (cat.padre is None or _plano(cat.padre.nombre) != _plano(partes[-2])):
        return None
    return cat


def faltantes(producto) -> list[str]:
    falta = []
    if producto.mascota not in MASCOTAS:
        falta.append("mascota")
    if producto.categoria_id is None:
        falta.append("categoria")
    if not (producto.descripcion or "").strip():
        falta.append("descripcion")
    return falta


def _filtro_falta(campo):
    if campo == "mascota":
        return ~Q(mascota__in=MASCOTAS)
    if campo == "categoria":
        return Q(categoria__isnull=True)
    return Q(descripcion__isnull=True) | Q(descripcion__regex=r"^\s*$")


def pendientes(empresa, *, falta=None, incluir_agotados=False):
    """Productos a los que les falta algo. `falta` limita a un solo campo."""
    base = productos_visibles(empresa, incluir_agotados=incluir_agotados)
    campos = [falta] if falta in CAMPOS else list(CAMPOS)
    condicion = Q()
    for c in campos:
        condicion |= _filtro_falta(c)
    return base.filter(condicion).select_related("categoria", "categoria__padre").order_by("nombre")


def conteos(empresa, *, incluir_agotados=False):
    base = productos_visibles(empresa, incluir_agotados=incluir_agotados)
    datos = {c: base.filter(_filtro_falta(c)).count() for c in CAMPOS}
    datos["total"] = pendientes(empresa, incluir_agotados=incluir_agotados).count()
    datos["catalogo"] = base.count()
    return datos


# --------------------------------------------------------------------------
# Cambios: se calculan primero (para mostrarlos) y se aplican después.
# --------------------------------------------------------------------------

@dataclass
class Cambio:
    sku: str
    nombre: str
    campo: str
    antes: str
    despues: str
    categoria_id: int | None = None  # solo para campo == "categoria"
    producto: object = None  # para mostrar la foto; no viaja en la firma
    # Categoría que la hoja «Categorías nuevas» crea en esta misma carga: no
    # tiene id todavía; se busca por nombre al aplicar (12/12/2026).
    categoria_ruta: str = ""

    def a_dict(self):
        return {"sku": self.sku, "campo": self.campo, "despues": self.despues,
                "categoria_id": self.categoria_id, "categoria_ruta": self.categoria_ruta}


@dataclass
class Revision:
    cambios: list = field(default_factory=list)
    errores: list = field(default_factory=list)  # (fila, sku, mensaje)
    sin_cambio: int = 0
    # 12/12/2026: hoja «Categorías nuevas» y filas que se dejan para revisar.
    acciones: list = field(default_factory=list)       # dicts, ver `_leer_acciones`
    para_revisar: list = field(default_factory=list)   # (fila, sku, nombre, nota)

    def por_categoria(self):
        """[(categoría destino, cuántos productos)] para el resumen."""
        from collections import Counter
        return Counter(c.despues for c in self.cambios if c.campo == "categoria").most_common()

    def cuantos(self, campo):
        return sum(1 for c in self.cambios if c.campo == campo)


def proponer(producto, *, mascota="", categoria=None, descripcion="") -> list[Cambio]:
    """Lista de cambios para un producto. Vacío = no tocar (la regla)."""
    cambios = []
    if mascota and mascota != producto.mascota:
        cambios.append(Cambio(producto.sku, producto.nombre, "mascota", producto.mascota, mascota, producto=producto))
    if categoria is not None and categoria.id != producto.categoria_id:
        cambios.append(Cambio(producto.sku, producto.nombre, "categoria",
                              etiqueta_categoria(producto.categoria), etiqueta_categoria(categoria),
                              categoria_id=categoria.id, producto=producto))
    descripcion = (descripcion or "").strip()
    if descripcion and descripcion != (producto.descripcion or "").strip():
        cambios.append(Cambio(producto.sku, producto.nombre, "descripcion", producto.descripcion or "", descripcion, producto=producto))
    return cambios


@transaction.atomic
def aplicar(empresa, cambios: list[dict]) -> int:
    """Aplica cambios ya revisados. Devuelve cuántos productos se tocaron.

    Se vuelve a validar todo acá: entre la vista previa y la confirmación
    puede haber pasado tiempo, y lo que llega del navegador no se asume
    bueno solo porque lo firmamos nosotros."""
    por_sku = {}
    for c in cambios:
        por_sku.setdefault(c["sku"], []).append(c)
    tocados = 0
    for sku, lista in por_sku.items():
        producto = Producto.objects.select_for_update().filter(empresa=empresa, sku=sku).first()
        if producto is None:
            continue
        campos = []
        for c in lista:
            if c["campo"] == "mascota" and c["despues"] in MASCOTAS:
                producto.mascota = c["despues"]
                campos.append("mascota")
            elif c["campo"] == "categoria" and (c.get("categoria_id") or c.get("categoria_ruta")):
                cat = (Categoria.objects.filter(pk=c["categoria_id"]).first() if c.get("categoria_id")
                       else buscar_categoria(c["categoria_ruta"]))
                if cat is not None:
                    producto.categoria = cat
                    campos.append("categoria")
            elif c["campo"] == "descripcion" and (c["despues"] or "").strip():
                producto.descripcion = c["despues"].strip()
                campos.append("descripcion")
        if campos:
            producto.save(update_fields=campos + ["actualizado_en"])
            tocados += 1
    return tocados


# --------------------------------------------------------------------------
# Excel
# --------------------------------------------------------------------------

_COLUMNAS = ["Código (SKU)", "Nombre", "Existencia", "Mascota", "Categoría", "Descripción", "Le falta"]


def exportar_excel(productos) -> bytes:
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Font, PatternFill
    from openpyxl.worksheet.datavalidation import DataValidation

    wb = Workbook()
    ws = wb.active
    ws.title = HOJA_PRODUCTOS
    ws.append(_COLUMNAS)
    negrita = Font(bold=True, color="FFFFFF")
    for celda in ws[1]:
        celda.font = negrita
        celda.fill = PatternFill("solid", fgColor="0B3161")
    editable = PatternFill("solid", fgColor="FFF7E6")
    n = 1
    for p in productos:
        n += 1
        ws.append([
            p.sku, p.nombre, float(p.stock_actual), p.mascota,
            etiqueta_categoria(p.categoria), p.descripcion or "",
            ", ".join(ETIQUETA_CAMPO[f] for f in faltantes(p)),
        ])
        ws.cell(row=n, column=1).number_format = "@"
        for col in (4, 5, 6):
            ws.cell(row=n, column=col).fill = editable
        ws.cell(row=n, column=6).alignment = Alignment(wrap_text=True, vertical="top")
    for letra, ancho in zip("ABCDEFG", (14, 46, 11, 16, 38, 70, 30)):
        ws.column_dimensions[letra].width = ancho
    ws.freeze_panes = "C2"

    op = wb.create_sheet(HOJA_OPCIONES)
    op.append(["Mascota", "Categoría"])
    for celda in op[1]:
        celda.font = Font(bold=True)
    cats = [etq for _, etq in opciones_categoria()]
    for i in range(max(len(MASCOTAS), len(cats))):
        op.append([MASCOTAS[i] if i < len(MASCOTAS) else None, cats[i] if i < len(cats) else None])
    op.column_dimensions["A"].width = 16
    op.column_dimensions["B"].width = 44

    if n > 1:
        dv_m = DataValidation(type="list", formula1=f"={HOJA_OPCIONES}!$A$2:$A${len(MASCOTAS) + 1}", allow_blank=True)
        dv_c = DataValidation(type="list", formula1=f"={HOJA_OPCIONES}!$B$2:$B${len(cats) + 1}", allow_blank=True)
        ws.add_data_validation(dv_m)
        ws.add_data_validation(dv_c)
        dv_m.add(f"D2:D{n}")
        dv_c.add(f"E2:E{n}")

    salida = BytesIO()
    wb.save(salida)
    return salida.getvalue()


def _texto_celda(valor) -> str:
    if valor is None:
        return ""
    if isinstance(valor, float) and valor.is_integer():
        valor = int(valor)
    return str(valor).strip()


HOJA_CATEGORIAS = "Categorías nuevas"
NO_TOCAR = ("(se queda)", "(vacia)", "(vacía)", "-")
_RENOMBRE = re.compile(r"[«\"']?\s*(.+?)\s*[»\"']?\s*(?:→|->|=>)\s*[«\"']?\s*(.+?)\s*[»\"']?\s*$")


def _leer_acciones(wb, rev):
    """Hoja «Categorías nuevas»: [{accion, padre, nombre, nuevo, estado}].
    estado: «crear» / «renombrar» (se hace), «ya existe» / «ya hecho» (no hay
    nada que hacer) o «error» (se avisa y no se hace)."""
    hoja = next((n for n in wb.sheetnames if _plano(n) == _plano(HOJA_CATEGORIAS)), None)
    if hoja is None:
        return
    existentes = {_plano(c.nombre): c for c in Categoria.objects.select_related("padre")}
    nuevas = set()
    filas = wb[hoja].iter_rows(values_only=True)
    next(filas, None)
    for n, fila in enumerate(filas, start=2):
        fila = list(fila) + [None] * 3
        accion, donde, nombre = (_texto_celda(fila[0]), _texto_celda(fila[1]), _texto_celda(fila[2]))
        if not accion or not nombre:
            continue
        a = _plano(accion)
        padre = None if _plano(donde) in ("(principal)", "principal", "") else donde
        if "nombre" in a:
            m = _RENOMBRE.match(nombre.strip())
            if not m:
                rev.errores.append((n, "", f"Categorías nuevas: no entendí el cambio de nombre «{nombre}»."))
                continue
            viejo, nuevo = m.group(1).strip("«»\"' "), m.group(2).strip("«»\"' ")
            d = {"accion": "renombrar", "padre": padre, "nombre": viejo, "nuevo": nuevo}
            cat = existentes.get(_plano(viejo))
            if cat is None and _plano(nuevo) in existentes:
                d["estado"] = "ya hecho"
            elif cat is None:
                d["estado"] = "error"
                rev.errores.append((n, "", f"Categorías nuevas: no existe «{viejo}» para cambiarle el nombre."))
            elif _plano(nuevo) in existentes:
                d["estado"] = "error"
                rev.errores.append((n, "", f"Categorías nuevas: ya existe otra categoría «{nuevo}»."))
            elif padre and (cat.padre is None or _plano(cat.padre.nombre) != _plano(padre)):
                d["estado"] = "error"
                rev.errores.append((n, "", f"Categorías nuevas: «{viejo}» no está dentro de «{padre}»."))
            else:
                d["estado"] = "renombrar"
            rev.acciones.append(d)
            continue
        d = {"accion": "crear", "padre": padre, "nombre": nombre, "nuevo": ""}
        cat = existentes.get(_plano(nombre))
        if cat is not None:
            mismo_padre = (cat.padre is None and padre is None) or (
                cat.padre is not None and padre and _plano(cat.padre.nombre) == _plano(padre))
            d["estado"] = "ya existe" if mismo_padre else "error"
            if not mismo_padre:
                rev.errores.append((n, "", f"Categorías nuevas: ya existe «{nombre}» en otra rama; los nombres no se repiten."))
        elif padre and _plano(padre) not in existentes and _plano(padre) not in nuevas:
            d["estado"] = "error"
            rev.errores.append((n, "", f"Categorías nuevas: no existe la categoría principal «{padre}»."))
        else:
            d["estado"] = "crear"
            nuevas.add(_plano(nombre))
        rev.acciones.append(d)


def _categoria_planeada(texto, acciones):
    """Para una «Categoría nueva» que todavía no existe: (categoria_id,
    etiqueta, ruta) si la hoja «Categorías nuevas» la crea o la renombra; si
    no, None."""
    partes = [p.strip() for p in str(texto or "").replace(">", "›").split("›") if p.strip()]
    if not partes:
        return None
    hoja = _plano(partes[-1])
    padre = _plano(partes[-2]) if len(partes) > 1 else None
    for a in acciones:
        if a["estado"] not in ("crear", "renombrar"):
            continue
        if a["accion"] == "crear" and _plano(a["nombre"]) == hoja and padre == (_plano(a["padre"]) if a["padre"] else None):
            etiqueta = f"{a['padre']}{SEPARADOR}{a['nombre']}" if a["padre"] else a["nombre"]
            return None, etiqueta, etiqueta
        if a["accion"] == "renombrar" and hoja in (_plano(a["nombre"]), _plano(a["nuevo"])):
            cat = buscar_categoria(a["nombre"])
            if cat is not None:
                etiqueta = f"{cat.padre.nombre}{SEPARADOR}{a['nuevo']}" if cat.padre_id else a["nuevo"]
                return cat.id, etiqueta, ""
    return None


@transaction.atomic
def aplicar_categorias(acciones) -> dict:
    """Crea y renombra categorías de la hoja «Categorías nuevas» (antes de
    mover productos). Vuelve a validar: solo hace lo que sigue siendo válido."""
    from django.db.models import Max

    hecho = {"creadas": 0, "renombradas": 0}
    for a in acciones or []:
        if a.get("estado") == "renombrar":
            cat = buscar_categoria(a["nombre"])
            if cat is not None and buscar_categoria(a["nuevo"]) is None:
                cat.nombre = a["nuevo"][:80]
                cat.save(update_fields=["nombre"])
                hecho["renombradas"] += 1
        elif a.get("estado") == "crear" and buscar_categoria(a["nombre"]) is None:
            padre = buscar_categoria(a["padre"]) if a["padre"] else None
            if a["padre"] and padre is None:
                continue
            if padre is not None:
                # Pegada a su madre en los menús, igual que al crear desde Recibir mercadería.
                orden = padre.orden + 1
            else:
                orden = (Categoria.objects.filter(padre__isnull=True).aggregate(m=Max("orden"))["m"] or 0) + 10
            Categoria.objects.create(nombre=a["nombre"][:80], padre=padre, orden=min(orden, 32767))
            hecho["creadas"] += 1
    return hecho


def revisar_excel(empresa, archivo) -> Revision:
    """Lee el Excel subido y arma la lista de cambios, SIN aplicar nada."""
    from openpyxl import load_workbook

    rev = Revision()
    try:
        wb = load_workbook(archivo, read_only=True, data_only=True)
    except Exception:  # noqa: BLE001 — cualquier archivo que no sea xlsx válido
        rev.errores.append((None, "", "El archivo no se pudo abrir como Excel (.xlsx)."))
        return rev
    _leer_acciones(wb, rev)
    # La hoja de productos: «Productos» (el Excel que baja esta pantalla) o la
    # primera que traiga una columna de código (12/12/2026: «Reclasificación»).
    ws = wb[HOJA_PRODUCTOS] if HOJA_PRODUCTOS in wb.sheetnames else None
    if ws is None:
        for hoja in wb.worksheets:
            cabeza = [_plano(v) for v in (next(hoja.iter_rows(max_row=1, values_only=True), None) or [])]
            if any(c in cabeza for c in ("codigo (sku)", "sku", "codigo")):
                ws = hoja
                break
        ws = ws or wb.worksheets[0]
    filas = ws.iter_rows(values_only=True)
    encabezado = [_plano(v) for v in (next(filas, None) or [])]

    def col(*nombres):
        for nombre in nombres:
            if _plano(nombre) in encabezado:
                return encabezado.index(_plano(nombre))
        return None

    i_sku = col("Código (SKU)", "SKU", "Código", "Codigo")
    # «… nueva» primero: en la hoja de reclasificación también vienen las actuales.
    i_m = col("Mascota nueva", "Mascota")
    i_c = col("Categoría nueva", "Categoria nueva", "Categoría", "Categoria")
    i_d = col("Descripción", "Descripcion")
    i_nota, i_nom = col("Nota"), col("Producto", "Nombre")
    if i_sku is None:
        rev.errores.append((1, "", "No encontré la columna del código (SKU). Usá el Excel que descarga esta pantalla."))
        return rev

    productos = {p.sku: p for p in Producto.objects.filter(empresa=empresa).select_related("categoria", "categoria__padre")}
    vistos = set()
    for n, fila in enumerate(filas, start=2):
        def celda(i):
            return _texto_celda(fila[i]) if i is not None and i < len(fila) else ""

        sku = celda(i_sku)
        if not sku:
            continue
        if sku in vistos:
            rev.errores.append((n, sku, "El código aparece dos veces en el Excel; se usó la primera fila."))
            continue
        vistos.add(sku)
        producto = productos.get(sku)
        if producto is None:
            rev.errores.append((n, sku, "Ese código no existe en el ERP."))
            continue

        # «¿?» en la mascota: esa fila la revisa una persona; no se toca nada de ella.
        if "?" in celda(i_m):
            rev.para_revisar.append((n, sku, producto.nombre, celda(i_nota)))
            continue
        mascota = ""
        if celda(i_m) and _plano(celda(i_m)) not in NO_TOCAR:
            mascota = normalizar_mascota(celda(i_m)) or ""
            if not mascota:
                rev.errores.append((n, sku, f"Mascota «{celda(i_m)}» no válida. Opciones: {', '.join(MASCOTAS)}."))
        categoria = None
        planeada = None
        if celda(i_c) and _plano(celda(i_c)) not in NO_TOCAR:
            categoria = buscar_categoria(celda(i_c))
            if categoria is None:
                planeada = _categoria_planeada(celda(i_c), rev.acciones)
                if planeada is None:
                    rev.errores.append((n, sku, f"Categoría «{celda(i_c)}» no existe. Copiala de la hoja «{HOJA_OPCIONES}»."))

        cambios = proponer(producto, mascota=mascota, categoria=categoria, descripcion=celda(i_d))
        # Si la categoría destino se renombra en esta misma carga, se muestra
        # con el nombre que va a quedar.
        for c in cambios:
            if c.campo == "categoria" and categoria is not None:
                for a in rev.acciones:
                    if a["estado"] == "renombrar" and _plano(a["nombre"]) == _plano(categoria.nombre):
                        c.despues = (f"{categoria.padre.nombre}{SEPARADOR}{a['nuevo']}"
                                     if categoria.padre_id else a["nuevo"])
        if planeada is not None:
            cat_id, etiqueta, ruta = planeada
            if cat_id != producto.categoria_id:
                cambios.append(Cambio(producto.sku, producto.nombre, "categoria", etiqueta_categoria(producto.categoria),
                                      etiqueta, categoria_id=cat_id, producto=producto, categoria_ruta=ruta))
        if cambios:
            rev.cambios.extend(cambios)
        else:
            rev.sin_cambio += 1
    return rev
