"""Colores disponibles de un producto (11/12/2026, catalogo/colores.py).

Pedido de Oscar: un campo opcional «Colores disponibles» que se llena al
cargar la factura (Recibir mercadería y la carga desde Excel/.zip) y al
editar el producto, y que la API entrega como `colores`: lista de textos,
vacía si no tiene.
"""
import json
from decimal import Decimal
from itertools import count

from django.test import TestCase
from django.urls import reverse

from api.tests import BaseAPI
from catalogo import colores
from catalogo.models import Producto
from compras.test_carga_masiva import _excel
from compras.tests import BaseCompras
from inventario.test_ajustes import BaseAjustes

_FACTURAS = count(500)


class ElTexto(TestCase):
    def test_lista_y_normalizar(self):
        self.assertEqual(colores.lista("rojo, Azul ; negro/ ROJO,, "), ["Rojo", "Azul", "Negro"])
        self.assertEqual(colores.lista(""), [])
        self.assertEqual(colores.normalizar(" verde  menta;rosado "), "Verde menta, Rosado")


class EnLaAPI(BaseAPI):
    def filas(self):
        datos = self.client_autenticado.get(reverse("api:catalogo_productos")).json()
        return datos["results"] if isinstance(datos, dict) and "results" in datos else datos

    def test_lista_vacia_sin_colores_y_lista_con_colores(self):
        self.assertEqual(self.filas()[0]["colores"], [])
        Producto.objects.filter(pk=self.producto.pk).update(colores="Rojo, Azul, Negro")
        self.assertEqual(self.filas()[0]["colores"], ["Rojo", "Azul", "Negro"])
        detalle = self.client_autenticado.get(reverse("api:catalogo_producto_detalle", args=[self.producto.sku]))
        self.assertEqual(detalle.json()["colores"], ["Rojo", "Azul", "Negro"])


class AlEditar(BaseAjustes):
    def test_se_guarda_ordenado(self):
        url = reverse("inventario:ajuste_producto", args=[self.producto.pk])
        self.client.post(url, {"accion": "datos", "nombre": self.producto.nombre, "codigo_barras": "",
                               "marca": "", "categoria": "", "presentacion": "", "colores": "rojo; azul, rojo",
                               "mascota": "Perro", "descripcion": "", "peso_valor": "", "peso_unidad": "",
                               "stock_minimo": "2", "cabys": "", "activo": "on", "precio_venta": "9900"})
        self.producto.refresh_from_db()
        self.assertEqual(self.producto.colores, "Rojo, Azul")


class AlCargarLaFactura(BaseCompras):
    def setUp(self):
        super().setUp()
        self.client.force_login(self.usuario)

    def test_producto_nuevo_en_recibir_mercaderia(self):
        r = self.client.post(reverse("compras:producto_nuevo"), content_type="application/json",
                             data=json.dumps({"nombre": "Pechera acolchada", "precio_venta": 9900,
                                              "colores": "negro, rosado"}))
        self.assertTrue(r.json()["ok"], r.json())
        self.assertEqual(Producto.objects.get(nombre="Pechera acolchada").colores, "Negro, Rosado")

    def test_columna_colores_en_la_carga_desde_excel(self):
        encabezado = ("Código (SKU)", "Nombre", "Cantidad", "Costo unitario", "Precio de venta", "Colores")
        r = self.client.post(reverse("compras:carga_masiva"), {
            "proveedor_id": self.proveedor.pk, "factura_proveedor": f"F-{next(_FACTURAS)}", "forma_pago": "CON", "banco": "BN",
            "archivo": _excel([["C-1", "Collar luminoso", 2, 500, 1500, "rojo, verde"],
                               ["P-001", "", 1, 10000, "", "azul"]], encabezado)})
        self.assertIn("firma", r.context, [f.errores for f in r.context["revision"].filas])
        self.client.post(reverse("compras:carga_masiva_confirmar"), {"firma": r.context["firma"]})
        self.assertEqual(Producto.objects.get(sku="C-1").colores, "Rojo, Verde")
        self.assertEqual(Producto.objects.get(sku="P-001").colores, "Azul")      # existente sin colores: se llena
        Producto.objects.filter(sku="P-001").update(colores="Negro")
        r = self.client.post(reverse("compras:carga_masiva"), {
            "proveedor_id": self.proveedor.pk, "factura_proveedor": f"F-{next(_FACTURAS)}", "forma_pago": "CON", "banco": "BN",
            "archivo": _excel([["P-001", "", 1, 10000, "", "blanco"]], encabezado)})
        self.client.post(reverse("compras:carga_masiva_confirmar"), {"firma": r.context["firma"]})
        self.assertEqual(Producto.objects.get(sku="P-001").colores, "Negro")     # ya tenía: no se pisa

    def test_la_plantilla_trae_la_columna(self):
        from compras.carga_masiva import COLUMNAS
        self.assertIn("colores", [c for c, _, _ in COLUMNAS])
