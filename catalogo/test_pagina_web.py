"""Página web: qué se ve en el sitio y los medicamentos que no se publican
(30/11/2026, caso Guardian). Ver catalogo/web.py."""
from decimal import Decimal
from importlib import import_module

from django.apps import apps
from django.contrib.auth.models import Group, User
from django.test import TestCase
from django.urls import reverse

from core.models import Empresa

from . import web
from .consultas import publicados_en_web
from .models import Categoria, Producto


class Base(TestCase):
    def setUp(self):
        self.empresa = Empresa.objects.create(nombre="AllPet Test")
        self.salud = Categoria.objects.create(nombre="Salud y cuidado")
        self.higiene = Categoria.objects.create(nombre="Higiene y aseo")
        self.antip = Categoria.objects.create(nombre="Antiparasitarios", padre=self.salud)
        self.gerente = User.objects.create_user("g", password="x", is_staff=True, is_superuser=True)

    def prod(self, nombre, categoria=None, descripcion="", publicar=True):
        p = Producto.objects.create(empresa=self.empresa, sku=nombre[:20], nombre=nombre, categoria=categoria,
                                    descripcion=descripcion, precio_venta=Decimal("1000"))
        if publicar and not p.publicar_web:     # como estaban antes del 30/11
            Producto.objects.filter(pk=p.pk).update(publicar_web=True, web_nota="")
            p.refresh_from_db()
        return p


class ComoSeReconoce(Base):
    def test_lo_que_estaba_publicado_el_30_11(self):
        casos = [
            ("Guardian 1000 L (20,1 a 40 kg) azul", self.antip, "", True),
            ("Frontline Plus pipeta antipulgas para gato", self.antip, "", True),
            ("Collar antipulgas 8 meses", self.salud, "", True),
            ("One 30 tabletas", self.antip, "One, desparasitante interno de amplio espectro", True),
            ("Neocan 120 ml", self.salud, "Antidiarreico de uso veterinario (Wellco)", True),
            ("Shampoo Mr Dog 480 ml", self.higiene, "champú antipulgas para perros", False),
            ("Vitawell 50 tabletas", self.salud, "Suplemento vitamínico y mineral", False),
            ("Collar de cadena", None, "22 pulgadas de largo", False),
        ]
        for nombre, cat, desc, seguro in casos:
            p = Producto(nombre=nombre, categoria=cat, descripcion=desc)
            self.assertEqual(bool(web.es_medicamento(p)), seguro, nombre)
        self.assertTrue(web.parece_medicamento(Producto(nombre="Shampoo Mr Dog", categoria=self.higiene,
                                                        descripcion="champú antipulgas")))
        self.assertTrue(web.parece_medicamento(Producto(nombre="Vitawell 50 tabletas", categoria=self.salud)))
        self.assertFalse(web.parece_medicamento(Producto(nombre="Collar de cadena", descripcion="22 pulgadas")))

    def test_un_medicamento_nuevo_entra_oculto(self):
        p = Producto.objects.create(empresa=self.empresa, sku="HES-UN47", nombre="Guardian 1000 L",
                                    categoria=self.antip, precio_venta=Decimal("17750"))
        self.assertFalse(p.publicar_web)
        self.assertIn("medicamento", p.web_nota)
        self.assertNotIn(p, publicados_en_web(self.empresa))
        juguete = Producto.objects.create(empresa=self.empresa, sku="J-1", nombre="Pelota", precio_venta=1)
        self.assertTrue(juguete.publicar_web)

    def test_la_migracion_oculta_los_que_ya_estaban(self):
        g = self.prod("Guardian 500 M", self.antip)
        one = self.prod("One Suspensión 30 ml", self.antip, "desparasitante interno")
        vit = self.prod("Vitawell 50 tabletas", self.salud, "Suplemento vitamínico")
        sh = self.prod("Shampoo Mr Dog", self.higiene, "champú antipulgas")
        import_module("catalogo.migrations.0018_publicar_web_facil_y_medicamentos").ocultar_medicamentos(apps, None)
        for p in (g, one, vit, sh):
            p.refresh_from_db()
        self.assertEqual([g.publicar_web, one.publicar_web, vit.publicar_web, sh.publicar_web],
                         [False, False, True, True])
        self.assertIn("Ocultado el 30/11/2026", g.web_nota)


class Pantalla(Base):
    def setUp(self):
        super().setUp()
        self.guardian = self.prod("Guardian 1000 L", self.antip)
        self.vit = self.prod("Vitawell 50 tabletas", self.salud)
        self.pelota = self.prod("Pelota de tenis")
        self.client.force_login(self.gerente)
        self.url = reverse("catalogo:web")

    def test_avisa_y_oculta_de_un_toque(self):
        r = self.client.get(self.url)
        self.assertContains(r, "Revisá: 2 productos")
        revisar = {p.pk: seguro for p, _, seguro in r.context["revisar"]}
        self.assertEqual(revisar, {self.guardian.pk: True, self.vit.pk: False})
        r = self.client.post(self.url, {"accion": "ocultar", "ids": [self.guardian.pk]})
        self.assertEqual(r.status_code, 302)
        self.guardian.refresh_from_db()
        self.assertFalse(self.guardian.publicar_web)
        self.assertTrue(self.guardian.web_revisado)
        self.client.post(self.url, {"accion": "dejar", "ids": [self.vit.pk]})
        r = self.client.get(self.url)
        self.assertEqual(r.context["revisar"], [])
        self.vit.refresh_from_db()
        self.assertTrue(self.vit.publicar_web)

    def test_interruptor_y_varios(self):
        r = self.client.post(self.url, {"accion": "uno", "producto": self.pelota.pk, "publicar": "0"},
                             HTTP_X_REQUESTED_WITH="fetch")
        self.assertEqual(r.json(), {"ok": True, "publicar": False, "cambio": 1})
        self.client.post(self.url, {"accion": "mostrar", "ids": [self.pelota.pk, self.guardian.pk]})
        self.assertEqual(publicados_en_web(self.empresa).filter(pk__in=[self.pelota.pk, self.guardian.pk]).count(), 2)
        r = self.client.get(self.url, {"ver": "no"})
        self.assertNotContains(r, "Pelota de tenis")
        r = self.client.get(self.url, {"q": "pelota"})
        self.assertEqual([p.pk for p in r.context["productos"]], [self.pelota.pk])

    def test_el_cajero_no_entra(self):
        cajero = User.objects.create_user("c", password="x", is_staff=True)
        cajero.groups.add(Group.objects.get_or_create(name="Cajero")[0])
        self.client.force_login(cajero)
        self.assertNotEqual(self.client.get(self.url).status_code, 200)
