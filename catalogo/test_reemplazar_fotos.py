"""Reemplazar fotos por zip (17/12/2026, catalogo/reemplazar_fotos.py).

Fija: la vista previa no toca nada; al confirmar cambia solo los códigos que
existen una vez; la foto anterior se guarda, se puede deshacer y, ya
revisado, borrar; un código que no existe o una foto igual no se tocan.
"""
import io
import shutil
import tempfile
import zipfile

from django.contrib.auth.models import User
from django.core.files.base import ContentFile
from django.core.files.storage import default_storage
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from django.urls import reverse
from PIL import Image

from core.models import Empresa

from .models import Producto, ReemplazoFoto

_MEDIA = tempfile.mkdtemp()


def _webp(color):
    b = io.BytesIO()
    Image.new("RGB", (40, 40), color).save(b, "WEBP")
    return b.getvalue()


def _zip(fotos):
    b = io.BytesIO()
    with zipfile.ZipFile(b, "w") as z:
        for nombre, contenido in fotos.items():
            z.writestr(nombre, contenido)
    return SimpleUploadedFile("FOTOS.zip", b.getvalue(), content_type="application/zip")


@override_settings(MEDIA_ROOT=_MEDIA)
class ReemplazarFotos(TestCase):
    @classmethod
    def tearDownClass(cls):
        super().tearDownClass()
        shutil.rmtree(_MEDIA, ignore_errors=True)

    def setUp(self):
        self.empresa = Empresa.objects.create(nombre="ALLPETCR.COM")
        self.vieja = default_storage.save("productos/GOS-980.png", ContentFile(_webp("red")))
        self.p = Producto.objects.create(empresa=self.empresa, sku="GOS-980", nombre="Gosbi", precio_venta=1000,
                                         imagen=self.vieja)
        self.otro = Producto.objects.create(empresa=self.empresa, sku="AFD-1", nombre="Otro", precio_venta=1000)
        User.objects.create_user("oscar", password="x", is_staff=True, is_superuser=True)
        self.client.login(username="oscar", password="x")
        self.url = reverse("catalogo:fotos_reemplazar")

    def _subir(self, fotos):
        return self.client.post(self.url, {"archivo": _zip(fotos)})

    def test_vista_previa_no_cambia_nada(self):
        r = self._subir({"GOS-980.webp": _webp("blue"), "NO-EXISTE.webp": _webp("blue"),
                         "afd-1.webp": _webp("green"), "leame.txt": b"hola"})
        self.assertEqual(r.status_code, 200)
        rev = r.context["rev"]
        self.assertEqual(sorted(f.sku for f in rev.cambian), ["AFD-1", "GOS-980"])   # mayúsculas no importan
        self.assertEqual([f.sku for f in rev.no_cambian], ["NO-EXISTE"])
        self.assertTrue(rev.errores)                                                 # el .txt
        self.p.refresh_from_db()
        self.assertEqual(self.p.imagen, self.vieja)

    def test_confirmar_cambia_guarda_la_anterior_y_se_puede_deshacer(self):
        r = self._subir({"GOS-980.webp": _webp("blue")})
        r = self.client.post(self.url, {"firma": r.context["firma"]})
        self.assertEqual(r.status_code, 302)
        self.p.refresh_from_db()
        self.assertNotEqual(self.p.imagen, self.vieja)
        self.assertTrue(self.p.imagen.startswith("productos/GOS-980-"))
        self.assertTrue(default_storage.exists(self.vieja))                         # la anterior sigue
        rep = ReemplazoFoto.objects.get()
        self.assertEqual((rep.anterior, rep.nueva), (self.vieja, self.p.imagen))
        self.client.post(self.url, {"accion": "deshacer", "lote": rep.lote})
        self.p.refresh_from_db()
        self.assertEqual(self.p.imagen, self.vieja)

    def test_borrar_anteriores_cuando_ya_se_reviso(self):
        r = self._subir({"GOS-980.webp": _webp("blue")})
        self.client.post(self.url, {"firma": r.context["firma"]})
        rep = ReemplazoFoto.objects.get()
        self.client.post(self.url, {"accion": "borrar_anteriores", "lote": rep.lote})
        self.assertFalse(default_storage.exists(self.vieja))
        rep.refresh_from_db()
        self.assertEqual(rep.estado, ReemplazoFoto.Estado.LIMPIO)
        self.assertContains(self.client.get(self.url), "Revisado")

    def test_la_misma_foto_no_se_vuelve_a_poner(self):
        with default_storage.open(self.vieja, "rb") as f:
            igual = f.read()
        rev = self._subir({"GOS-980.webp": igual}).context["rev"]
        self.assertEqual(rev.cambian, [])
        self.assertIn("Ya tiene", rev.no_cambian[0].problema)

    def test_un_archivo_que_no_es_imagen_no_se_usa(self):
        rev = self._subir({"GOS-980.webp": b"no soy una foto"}).context["rev"]
        self.assertEqual(rev.cambian, [])

    def test_en_la_vista_previa_se_escoge_cual_se_queda(self):
        vieja_otro = default_storage.save("productos/AFD-1.png", ContentFile(_webp("yellow")))
        self.otro.imagen = vieja_otro
        self.otro.save()
        r = self._subir({"GOS-980.webp": _webp("blue"), "AFD-1.webp": _webp("green")})
        self.assertContains(r, "Escogé cuál foto se queda")
        # Solo se marca GOS-980: AFD-1 se queda con la de hoy.
        self.client.post(self.url, {"firma": r.context["firma"], "elegir": "1", "usar": [str(self.p.pk)]})
        self.p.refresh_from_db()
        self.otro.refresh_from_db()
        self.assertNotEqual(self.p.imagen, self.vieja)
        self.assertEqual(self.otro.imagen, vieja_otro)
        self.assertEqual(list(ReemplazoFoto.objects.values_list("producto__sku", flat=True)), ["GOS-980"])

    def test_sin_marcar_ninguna_no_cambia_nada(self):
        r = self._subir({"GOS-980.webp": _webp("blue")})
        self.client.post(self.url, {"firma": r.context["firma"], "elegir": "1"})
        self.p.refresh_from_db()
        self.assertEqual(self.p.imagen, self.vieja)
        self.assertFalse(ReemplazoFoto.objects.exists())

    def test_dejar_la_anterior_en_un_solo_producto(self):
        vieja_otro = default_storage.save("productos/AFD-1.png", ContentFile(_webp("yellow")))
        self.otro.imagen = vieja_otro
        self.otro.save()
        r = self._subir({"GOS-980.webp": _webp("blue"), "AFD-1.webp": _webp("green")})
        self.client.post(self.url, {"firma": r.context["firma"]})
        lote = ReemplazoFoto.objects.first().lote
        self.assertContains(self.client.get(self.url), "Dejar la anterior")
        self.client.post(self.url, {"accion": "deshacer_uno", "lote": lote, "producto": str(self.otro.pk)})
        self.p.refresh_from_db()
        self.otro.refresh_from_db()
        self.assertEqual(self.otro.imagen, vieja_otro)                              # volvió
        self.assertNotEqual(self.p.imagen, self.vieja)                              # sigue la nueva
        self.assertEqual(ReemplazoFoto.objects.get(producto=self.otro).estado, ReemplazoFoto.Estado.DESHECHO)
        # «Borrar anteriores» ya no toca la del que volvió.
        self.client.post(self.url, {"accion": "borrar_anteriores", "lote": lote})
        self.assertTrue(default_storage.exists(vieja_otro))
        self.assertFalse(default_storage.exists(self.vieja))
