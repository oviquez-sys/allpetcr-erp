"""Factura proforma desde la caja (11/12/2026, ventas/proformas.py).

Pedido de Oscar: un botón «Proforma» junto a Efectivo/Tarjeta/SINPE/Mixto que
haga una factura proforma con el formato de la factura digital. Lo que fijan
estas pruebas:

- Cotiza EXACTAMENTE lo que la caja cobraría (misma función `precio_linea`):
  se compara contra una venta real con las mismas líneas.
- No es una venta: no toca inventario, caja ni facturas, y se puede cotizar
  sin existencia.
- Los mismos frenos que la caja: el cajero no cotiza un descuento de más.
- Se ve con la plantilla de la factura, rotulada «Factura proforma».
"""
import json
from decimal import Decimal

from django.contrib.auth.models import Group, User
from django.urls import reverse

from caja.models import MovimientoCaja
from catalogo.models import Impuesto, Producto
from core.models import Empresa
from inventario.models import MovimientoInventario

from . import proformas
from .models import FacturaVenta, Proforma
from .services import registrar_venta
from .tests import BaseVentas


class LaProforma(BaseVentas):
    def setUp(self):
        super().setUp()
        iva = Impuesto.objects.create(nombre="IVA general", tarifa=Decimal("13"))
        Producto.objects.filter(pk=self.producto.pk).update(impuesto=iva)
        self.empresa.regimen = Empresa.Regimen.TRADICIONAL
        self.empresa.save()
        self.producto.refresh_from_db()
        self.lineas = [{"producto_id": self.producto.pk, "cantidad": 2, "descuento_pct": 10},
                       {"producto_id": self.producto.pk, "cantidad": 1, "precio_final": 4500}]

    def crear(self, **kw):
        return proformas.crear(empresa=self.empresa, sucursal=self.sucursal, lineas=kw.pop("lineas", self.lineas),
                               usuario=self.usuario, **kw)

    def test_cotiza_lo_mismo_que_cobraria_la_caja(self):
        p = self.crear(nombre="Veterinaria San José")
        f = registrar_venta(sesion_caja=self.sesion, medio_pago="EFE", usuario=self.usuario, lineas=self.lineas)
        self.assertEqual((p.subtotal, p.impuesto, p.descuento, p.total), (f.subtotal, f.impuesto, f.descuento, f.total))
        self.assertEqual(p.total, Decimal("13500"))          # 2×5000 −10 % + 4500
        self.assertEqual(p.numero, "PRO-00000001")
        self.assertEqual(p.nombre_cliente, "Veterinaria San José")

    def test_no_es_una_venta(self):
        kardex, caja, facturas = (MovimientoInventario.objects.count(), MovimientoCaja.objects.count(),
                                  FacturaVenta.objects.count())
        self.crear()
        self.producto.refresh_from_db()
        self.assertEqual(self.producto.stock_actual, Decimal("10"))
        self.assertEqual((MovimientoInventario.objects.count(), MovimientoCaja.objects.count(),
                          FacturaVenta.objects.count()), (kardex, caja, facturas))

    def test_se_cotiza_sin_existencia(self):
        p = self.crear(lineas=[{"producto_id": self.producto.pk, "cantidad": 50}])
        self.assertEqual(p.total, Decimal("250000"))

    def test_los_mismos_frenos_que_la_caja(self):
        from django.core.exceptions import ValidationError
        with self.assertRaises(ValidationError):
            self.crear(lineas=[{"producto_id": self.producto.pk, "cantidad": 1, "descuento_pct": 30}])
        p = self.crear(lineas=[{"producto_id": self.producto.pk, "cantidad": 1, "descuento_pct": 30}],
                       permitir_descuento_alto=True)
        self.assertEqual(p.total, Decimal("3500"))

    def test_desde_la_caja_y_su_pagina(self):
        self.client.force_login(self.usuario)
        r = self.client.post(reverse("ventas:proforma_crear"), content_type="application/json",
                             data=json.dumps({"lineas": self.lineas, "nombre": "Ana Mora", "nota": "Retira el lunes"})).json()
        self.assertTrue(r["ok"], r)
        html = self.client.get(r["url"]).content.decode()
        self.assertIn("Factura proforma", html)
        self.assertIn("Ana Mora", html)
        self.assertIn("Válida hasta", html)
        self.assertIn("Retira el lunes", html)
        self.assertIn("13.500", html)
        self.assertNotIn("Método de pago", html)
        self.assertIn("cotización sin valor fiscal", html)
        self.assertIn('class="prod-con-foto"', html)          # con la foto de cada producto (12/12/2026)
        self.assertIn('width:84px', html)
        self.assertEqual(Proforma.objects.count(), 1)

    def test_el_pos_tiene_el_boton(self):
        self.client.force_login(self.usuario)
        html = self.client.get(reverse("ventas:pos")).content.decode()
        self.assertIn("pedirProforma()", html)
        self.assertIn('id="dlgProforma"', html)

    def test_el_cajero_tambien_la_hace(self):
        cajero = User.objects.create_user("caja", password="x", is_staff=True)
        cajero.groups.add(Group.objects.get_or_create(name="Cajero")[0])
        from caja.services import abrir_caja
        self.client.force_login(cajero)
        r = self.client.post(reverse("ventas:proforma_crear"), content_type="application/json",
                             data=json.dumps({"lineas": [{"producto_id": self.producto.pk, "cantidad": 1}]})).json()
        self.assertTrue(r["ok"], r)       # caja compartida: usa la que está abierta
