"""Reemplazar fotos por zip (17/12/2026).

Oscar: «la carga masiva por zip solo pone foto a productos NUEVOS; estos ya
existen y tienen una foto mala: hay que REEMPLAZARLA». Un .zip con una foto
por producto, cada una llamada con el código (SKU) del producto: GOS-980.webp.

Reglas:
- **Vista previa primero** (no toca nada): código, nombre, foto actual y foto
  nueva. Las nuevas esperan en `cargas_pendientes/` (las mismas carpetas de la
  carga desde Excel, que se limpian solas a las 2 h) y la lista viaja firmada.
- El código del archivo tiene que ser el SKU EXACTO de un producto (también se
  acepta con otras mayúsculas). Si no existe, o si hay dos productos con ese
  código, no se toca y se avisa.
- La foto NO se procesa: llega lista (fondo blanco, 1024 px, webp) y se guarda
  tal cual. Solo se valida que sea una imagen de verdad (la misma validación
  de todas las pantallas de fotos).
- Se guarda con nombre nuevo, `<SKU>-<fecha y hora>.<ext>`: así el sitio web y
  cualquier caché ven una dirección distinta y muestran la nueva enseguida (la
  misma razón que en Ajustes de inventario).
- **La foto anterior NO se borra** al aplicar (pedido de Oscar). Queda anotada
  en `ReemplazoFoto` y se puede: «Deshacer» el lote (vuelve la anterior) o,
  cuando ya se revisó, «Borrar las fotos anteriores». Una anterior que todavía
  usa otro producto no se borra nunca.
"""
import posixpath
import uuid
import zipfile
from dataclasses import dataclass

from django.core.exceptions import ValidationError
from django.core.files.base import ContentFile
from django.core.files.storage import default_storage
from django.db import transaction
from django.utils import timezone

from core.imagenes import guardar_imagen_producto, ruta_miniatura, url_imagen_producto, url_miniatura, ya_guardada_igual

from .models import Producto, ReemplazoFoto

EXTENSIONES = (".jpg", ".jpeg", ".png", ".webp")
MAX_FOTOS = 600
MAX_DESCOMPRIMIDO = 300 * 1024 * 1024


@dataclass
class Fila:
    archivo: str
    sku: str
    producto_id: int | None = None
    nombre: str = ""
    actual: str = ""          # URL de la miniatura de la foto de hoy
    pendiente: str = ""       # ruta de la foto nueva en espera
    nueva: str = ""           # URL de la foto nueva para mostrarla
    problema: str = ""        # vacío = se va a cambiar

    @property
    def ok(self):
        return not self.problema

    def a_dict(self):
        return {"producto_id": self.producto_id, "sku": self.sku, "pendiente": self.pendiente}


@dataclass
class Revision:
    filas: list
    errores: list

    @property
    def cambian(self):
        return [f for f in self.filas if f.ok]

    @property
    def no_cambian(self):
        return [f for f in self.filas if not f.ok]


def _producto(empresa, sku):
    """(producto, problema). Exacto primero; si no, sin importar mayúsculas."""
    base = Producto.objects.filter(empresa=empresa)
    encontrados = list(base.filter(sku=sku)[:2]) or list(base.filter(sku__iexact=sku)[:2])
    if not encontrados:
        return None, "No hay ningún producto con ese código."
    if len(encontrados) > 1:
        return None, "Hay más de un producto con ese código: no se tocó ninguno."
    return encontrados[0], ""


def revisar(empresa, archivo) -> Revision:
    from compras.carga_masiva import CARPETA_PENDIENTES, _limpiar_pendientes_viejos
    from compras.views import _validar_foto

    rev = Revision(filas=[], errores=[])
    if not (getattr(archivo, "name", "") or "").lower().endswith(".zip"):
        rev.errores.append("Subí un archivo .zip con las fotos.")
        return rev
    try:
        zf = zipfile.ZipFile(archivo)
        entradas = [i for i in zf.infolist() if not i.is_dir()]
    except zipfile.BadZipFile:
        rev.errores.append("El .zip está dañado o no es un .zip.")
        return rev
    if sum(i.file_size for i in entradas) > MAX_DESCOMPRIMIDO:
        rev.errores.append("El .zip descomprimido pasa de 300 MB. Divídalo en partes.")
        return rev

    _limpiar_pendientes_viejos()
    carpeta = f"{CARPETA_PENDIENTES}/{timezone.now():%Y%m%d%H%M}-{uuid.uuid4().hex}"
    vistos = {}
    for info in sorted(entradas, key=lambda i: i.filename.lower()):
        nombre = posixpath.basename(info.filename.replace("\\", "/"))
        if not nombre or nombre.startswith((".", "~$")) or "__MACOSX" in info.filename:
            continue                                   # basura de Mac y Windows al comprimir
        base, ext = posixpath.splitext(nombre)
        sku = base.strip()
        if ext.lower() not in EXTENSIONES:
            rev.errores.append(f"«{nombre}» no es una foto (.webp, .jpg o .png): no se usa.")
            continue
        if len(rev.filas) >= MAX_FOTOS:
            rev.errores.append(f"El .zip trae más de {MAX_FOTOS} fotos. Divídalo en partes.")
            break
        fila = Fila(archivo=nombre, sku=sku)
        rev.filas.append(fila)
        if sku.lower() in vistos:
            fila.problema = f"Hay dos fotos para este código («{vistos[sku.lower()]}» y «{nombre}»)."
            continue
        vistos[sku.lower()] = nombre
        contenido = zf.read(info)
        try:
            ext_real = _validar_foto(contenido)
        except ValidationError as e:
            fila.problema = " ".join(e.messages)
            continue
        producto, problema = _producto(empresa, sku)
        if producto is not None:
            fila.producto_id, fila.nombre, fila.sku = producto.pk, producto.nombre, producto.sku
            fila.actual = url_miniatura(producto.imagen, producto.actualizado_en) if producto.imagen else ""
            if producto.imagen and ya_guardada_igual(producto.imagen, contenido):
                problema = "Ya tiene exactamente esta foto."
        fila.problema = problema
        if fila.ok:
            fila.pendiente = default_storage.save(f"{carpeta}/{uuid.uuid4().hex[:12]}{ext_real}",
                                                  ContentFile(contenido))
            fila.nueva = url_imagen_producto(fila.pendiente)
    return rev


def aplicar(empresa, filas: list[dict], usuario=None) -> dict:
    """Cambia las fotos. Cada producto por separado: si uno falla, los demás
    igual quedan. Devuelve {"lote", "cambiadas": [...], "fallaron": [(sku, motivo)]}."""
    lote = f"FOT-{timezone.now():%Y%m%d-%H%M%S}"
    sello = f"{timezone.now():%Y%m%d%H%M%S}"
    cambiadas, fallaron = [], []
    for datos in filas:
        sku, pendiente = datos.get("sku", ""), datos.get("pendiente", "")
        try:
            with transaction.atomic():
                producto = Producto.objects.select_for_update().get(pk=datos.get("producto_id"), empresa=empresa)
                if producto.sku != sku:
                    raise ValidationError("El código del producto cambió desde la vista previa.")
                if not pendiente or not default_storage.exists(pendiente):
                    raise ValidationError("La foto en espera ya no está (pasaron más de 2 horas). Subí el zip de nuevo.")
                with default_storage.open(pendiente, "rb") as f:
                    contenido = f.read()
                ext = posixpath.splitext(pendiente)[1]
                anterior = producto.imagen or ""
                nueva = guardar_imagen_producto(f"{producto.sku}-{sello}{ext}", contenido)
                producto.imagen = nueva
                producto.save(update_fields=["imagen", "actualizado_en"])
                ReemplazoFoto.objects.create(empresa=empresa, lote=lote, producto=producto, anterior=anterior,
                                             nueva=nueva, usuario=usuario if getattr(usuario, "pk", None) else None)
            cambiadas.append(producto.sku)
        except (Producto.DoesNotExist, ValidationError) as e:
            fallaron.append((sku, " ".join(getattr(e, "messages", [])) or "El producto ya no existe."))
        except Exception:  # noqa: BLE001 — una foto que no se guarda no frena las demás
            import logging
            logging.getLogger(__name__).exception("No se pudo reemplazar la foto de %s", sku)
            fallaron.append((sku, "No se pudo guardar la foto (error del servidor)."))
        finally:
            if pendiente:
                try:
                    default_storage.delete(pendiente)
                except Exception:  # noqa: BLE001
                    pass
    return {"lote": lote, "cambiadas": cambiadas, "fallaron": fallaron}


def lotes(empresa, cuantos=10) -> list[dict]:
    """Los últimos lotes, con sus fotos (antes y ahora) para revisarlos."""
    claves = list(ReemplazoFoto.objects.filter(empresa=empresa).order_by("-creado_en")
                  .values_list("lote", flat=True).distinct()[:200])
    vistos, salida = set(), []
    for lote in claves:
        if lote in vistos:
            continue
        vistos.add(lote)
        filas = list(ReemplazoFoto.objects.filter(empresa=empresa, lote=lote).select_related("producto", "usuario"))
        for r in filas:
            r.url_anterior = url_imagen_producto(r.anterior) if r.anterior and r.estado != r.Estado.LIMPIO else ""
            r.url_nueva = url_imagen_producto(r.nueva)
        salida.append({
            "lote": lote, "filas": filas, "fecha": filas[0].creado_en, "usuario": filas[0].usuario,
            "aplicadas": sum(1 for r in filas if r.estado == r.Estado.APLICADO),
        })
        if len(salida) >= cuantos:
            break
    return salida


@transaction.atomic
def deshacer(empresa, lote, producto_id=None) -> int:
    """Vuelve la foto anterior a los productos del lote que todavía tienen la
    nueva (si a alguno le pusieron otra después, se respeta). Con producto_id,
    solo a ese producto («Dejar la anterior» en una sola foto)."""
    n = 0
    filas = ReemplazoFoto.objects.select_for_update().filter(empresa=empresa, lote=lote,
                                                             estado=ReemplazoFoto.Estado.APLICADO)
    if producto_id is not None:
        filas = filas.filter(producto_id=producto_id)
    for r in filas:
        p = r.producto
        if p.imagen == r.nueva:
            p.imagen = r.anterior
            p.save(update_fields=["imagen", "actualizado_en"])
            n += 1
        r.estado = ReemplazoFoto.Estado.DESHECHO
        r.save(update_fields=["estado"])
    return n


def borrar_anteriores(empresa, lote) -> int:
    """Ya revisado: borra del almacenamiento las fotos anteriores del lote (y
    sus miniaturas). Nunca una que todavía use algún producto."""
    n = 0
    for r in ReemplazoFoto.objects.filter(empresa=empresa, lote=lote, estado=ReemplazoFoto.Estado.APLICADO):
        if r.anterior and not Producto.objects.filter(empresa=empresa, imagen=r.anterior).exists():
            for ruta in (r.anterior, ruta_miniatura(r.anterior)):
                try:
                    if ruta and default_storage.exists(ruta):
                        default_storage.delete(ruta)
                except Exception:  # noqa: BLE001 — una foto vieja que queda no daña nada
                    pass
            n += 1
        r.estado = ReemplazoFoto.Estado.LIMPIO
        r.save(update_fields=["estado"])
    return n


def a_firmar(rev: Revision) -> list[dict]:
    return [f.a_dict() for f in rev.cambian]


def solo_elegidas(filas: list[dict], elegidas) -> tuple[list[dict], list[dict]]:
    """Separa las filas firmadas en (las que se cambian, las que se dejan como
    están) según los producto_id que quedaron marcados en la vista previa."""
    ids = {str(x) for x in elegidas}
    usar = [f for f in filas if str(f.get("producto_id")) in ids]
    dejar = [f for f in filas if str(f.get("producto_id")) not in ids]
    return usar, dejar


def soltar_pendientes(filas: list[dict]) -> None:
    """Borra ya las fotos en espera que no se van a usar (si no, se borran
    solas a las 2 horas)."""
    for f in filas:
        if f.get("pendiente"):
            try:
                default_storage.delete(f["pendiente"])
            except Exception:  # noqa: BLE001 — una foto en espera que queda no daña nada
                pass

