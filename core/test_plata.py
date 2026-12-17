"""«La plata» de «¿Cómo vamos?» (16/12/2026, core/plata.py) y el banco del SINPE.

Fija, con números a mano:
- tarjeta → Banco Nacional; SINPE → el banco elegido en la caja (vacío =
  Davivienda); en un pago mixto, solo la parte de SINPE va a ese banco;
- compras de contado y pagos a proveedores salen del banco anotado;
- la compra a crédito cuenta en «Compras» pero no en «Pagado» hasta pagarla;
- el inventario al empezar y al terminar sale del kardex.
"""
from decimal import Decimal

from django.urls import reverse
from django.utils import timezone

from compras import pagos
from compras.models import Proveedor
from compras.services import crear_y_recibir_compra
from ventas.services import registrar_venta
from ventas.tests import BaseVentas

from . import plata


class LaPlata(BaseVentas):
    def setUp(self):
        super().setUp()
        self.hoy = timezone.localdate()
        self.proveedor = Proveedor.objects.create(empresa=self.empresa, nombre="Belina")

    def _venta(self, medio, **kw):
        return registrar_venta(sesion_caja=self.sesion, medio_pago=medio, usuario=self.usuario,
                               lineas=[{"producto_id": self.producto.pk, "cantidad": 1}], **kw)

    def _compra(self, forma, banco="", costo=1000):
        return crear_y_recibir_compra(
            proveedor=self.proveedor, sucursal=self.sucursal, forma_pago=forma, banco=banco, usuario=self.usuario,
            lineas=[{"producto": self.producto, "cantidad": Decimal(2), "costo_unitario": Decimal(costo)}])

    def _banco(self, p, nombre):
        return next(b for b in p["por_banco"] if b["banco"] == nombre)

    def test_entradas_y_salidas_por_banco(self):
        self._venta("TAR")                                                  # 5000 → BN
        self._venta("SIN", banco_sinpe="BAC")                               # 5000 → BAC
        self._venta("SIN")                                                  # 5000 → Davivienda (por defecto)
        self._venta("MIX", pagos=[{"medio": "EFE", "monto": 2000}, {"medio": "SIN", "monto": 3000}],
                    banco_sinpe="BN")                                       # 3000 → BN
        self._venta("EFE")
        self._compra("CON", "DAV")                                          # 2000 sale de Davivienda
        self._compra("CRE")                                                 # 2000 a crédito: aún no sale
        self.proveedor.refresh_from_db()
        pagos.registrar_pago(empresa=self.empresa, proveedor=self.proveedor, monto=1500, banco="BAC")

        p = plata.calcular(self.empresa, self.hoy, self.hoy)
        self.assertEqual(p["cobrado"], Decimal("25000"))
        self.assertEqual((p["efectivo"], p["tarjeta"], p["sinpe"]), (Decimal("7000"), Decimal("5000"), Decimal("13000")))
        self.assertEqual(self._banco(p, "Banco Nacional")["entradas"], Decimal("8000"))
        self.assertEqual(self._banco(p, "BAC")["entradas"], Decimal("5000"))
        self.assertEqual(self._banco(p, "BAC")["salidas"], Decimal("1500"))
        self.assertEqual(self._banco(p, "Davivienda")["entradas"], Decimal("5000"))
        self.assertEqual(self._banco(p, "Davivienda")["salidas"], Decimal("2000"))
        self.assertEqual((p["compras"], p["compras_contado"], p["compras_credito"]),
                         (Decimal("4000"), Decimal("2000"), Decimal("2000")))
        self.assertEqual(p["pagado"], Decimal("3500"))
        self.assertEqual(p["queda"], Decimal("21500"))
        self.assertEqual(p["se_debe"], Decimal("500"))

    def test_inventario_al_empezar_y_al_terminar(self):
        # 10 unidades a ₡2.000 (de BaseVentas) = 20.000 antes de hoy... pero
        # entraron hoy, así que al empezar el día el inventario era 0.
        self._venta("EFE")                                                  # sale 1
        p = plata.calcular(self.empresa, self.hoy, self.hoy)
        self.assertEqual(p["inventario_inicio"], Decimal("0"))
        self.assertEqual(p["inventario_fin"], Decimal("18000"))

    def test_el_tablero_muestra_la_plata(self):
        self.client.force_login(self.usuario)
        r = self.client.get(reverse("core:tablero"))
        self.assertContains(r, "La plata")
        self.assertContains(r, "Davivienda")


class BancoDelSinpeEnLaCaja(BaseVentas):
    def test_la_caja_manda_el_banco(self):
        import json
        self.client.force_login(self.usuario)
        r = self.client.post(reverse("ventas:vender"), json.dumps({
            "medio_pago": "SIN", "banco_sinpe": "BAC", "sin_cliente": "NQ",
            "lineas": [{"producto_id": self.producto.pk, "cantidad": 1}]}), content_type="application/json")
        self.assertEqual(r.status_code, 200, r.content)
        from ventas.models import FacturaVenta
        self.assertEqual(FacturaVenta.objects.latest("id").banco_sinpe, "BAC")

    def test_la_caja_ofrece_los_tres_bancos(self):
        self.client.force_login(self.usuario)
        html = self.client.get(reverse("ventas:pos")).content.decode()
        self.assertIn('id="dlgSinpe"', html)
        for nombre in ("Banco Nacional", "BAC", "Davivienda"):
            self.assertIn(nombre, html)
