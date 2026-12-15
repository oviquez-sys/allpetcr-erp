"""Cambiar el precio desde Etiquetas (15/12/2026, inventario.views.etiqueta_precio).

Pedido de Oscar: en la pantalla de reimprimir etiquetas, poder cambiar el
precio «de la forma más simple posible». Lo que fijan estas pruebas:
- queda en el historial de precios (pasa por `cambiar_precio`);
- la etiqueta vuelve a «pendiente»: la pegada tiene el precio viejo;
- solo el gerente; el cajero imprime pero no decide precios.
"""
from decimal import Decimal

from django.contrib.auth.models import Group, User
from django.urls import reverse
from django.utils import timezone

from catalogo.models import CambioPrecio

from .tests import BaseInventario


class PrecioDesdeEtiquetas(BaseInventario):
    def setUp(self):
        super().setUp()
        self.gerente = User.objects.create_user("oscar", password="x", is_staff=True, is_superuser=True)
        self.url = reverse("inventario:etiqueta_precio", args=[self.producto.pk])
        self.producto.etiqueta_impresa_en = timezone.now()
        self.producto.save(update_fields=["etiqueta_impresa_en"])

    def test_cambia_el_precio_lo_registra_y_deja_la_etiqueta_pendiente(self):
        self.client.force_login(self.gerente)
        r = self.client.post(self.url, {"precio": "₡1.590"})
        self.assertEqual(r.status_code, 200)
        d = r.json()
        self.assertTrue(d["ok"])
        self.assertEqual(d["precio"], 1590.0)
        self.assertIsNotNone(d["margen"])
        self.producto.refresh_from_db()
        self.assertEqual(self.producto.precio_venta, Decimal("1590"))
        self.assertIsNone(self.producto.etiqueta_impresa_en)
        cambio = CambioPrecio.objects.get(producto=self.producto)
        self.assertEqual((cambio.valor_anterior, cambio.valor_nuevo, cambio.usuario), (Decimal("1000"), Decimal("1590"), self.gerente))
        self.assertEqual(cambio.motivo, "Desde Etiquetas")

    def test_mismo_precio_o_vacio_no_cambia_nada(self):
        self.client.force_login(self.gerente)
        self.assertEqual(self.client.post(self.url, {"precio": "1000"}).status_code, 400)
        self.assertEqual(self.client.post(self.url, {"precio": ""}).status_code, 400)
        self.assertEqual(CambioPrecio.objects.count(), 0)
        self.producto.refresh_from_db()
        self.assertIsNotNone(self.producto.etiqueta_impresa_en)

    def test_el_cajero_no_puede(self):
        cajero = User.objects.create_user("caja", password="x", is_staff=True)
        cajero.groups.add(Group.objects.get_or_create(name="Cajero")[0])
        self.client.force_login(cajero)
        r = self.client.post(self.url, {"precio": "2000"})
        self.assertNotEqual(r.status_code, 200)
        self.producto.refresh_from_db()
        self.assertEqual(self.producto.precio_venta, Decimal("1000"))
        # Y en su pantalla el precio no se puede tocar.
        html = self.client.get(reverse("inventario:etiquetas")).content.decode()
        self.assertIn("const PUEDE_PRECIO = false", html)

    def test_el_gerente_ve_el_precio_editable(self):
        self.client.force_login(self.gerente)
        html = self.client.get(reverse("inventario:etiquetas")).content.decode()
        self.assertIn("const PUEDE_PRECIO = true", html)
