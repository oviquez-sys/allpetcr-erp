"""Pagos a proveedores y banco de las compras (16/12/2026, compras/pagos.py).

Hasta ese día el saldo de un proveedor solo subía (cada compra a crédito) y no
había cómo registrar el pago. Lo que fijan estas pruebas:
- el pago baja el saldo y hace el asiento CxP contra Bancos;
- no se paga más de lo que se debe, ni sin banco;
- anular devuelve el saldo y revierte el asiento;
- una compra de contado guarda el banco del que salió; una de crédito no.
"""
from decimal import Decimal

from django.core.exceptions import ValidationError
from django.urls import reverse

from contabilidad.models import LineaAsiento

from . import pagos
from .models import PagoProveedor
from .services import _cuenta_cxp, crear_y_recibir_compra, recibir_compra
from .tests import BaseCompras


class PagosAProveedores(BaseCompras):
    def setUp(self):
        super().setUp()
        recibir_compra(compra=self.nueva_compra(10, 5000, forma="CRE"), usuario=self.usuario)
        self.proveedor.refresh_from_db()

    def test_el_pago_baja_lo_que_se_debe_y_hace_el_asiento(self):
        self.assertEqual(self.proveedor.saldo, Decimal("50000"))
        pago = pagos.registrar_pago(empresa=self.empresa, proveedor=self.proveedor, monto="30.000",
                                    banco="BAC", usuario=self.usuario, referencia="TRF-1")
        self.proveedor.refresh_from_db()
        self.assertEqual(self.proveedor.saldo, Decimal("20000"))
        self.assertEqual((pago.monto, pago.banco, pago.numero), (Decimal("30000"), "BAC", "PP-00000001"))
        cxp = LineaAsiento.objects.filter(cuenta=_cuenta_cxp(self.empresa), asiento__referencia=pago.numero).get()
        self.assertEqual(cxp.debe, Decimal("30000"))
        self.assertEqual(self.saldo("bancos")[1], Decimal("30000"))       # salió del banco

    def test_no_se_paga_de_mas_ni_sin_banco(self):
        with self.assertRaises(ValidationError):
            pagos.registrar_pago(empresa=self.empresa, proveedor=self.proveedor, monto=60000, banco="BN")
        with self.assertRaises(ValidationError):
            pagos.registrar_pago(empresa=self.empresa, proveedor=self.proveedor, monto=1000, banco="")
        self.assertEqual(PagoProveedor.objects.count(), 0)

    def test_anular_devuelve_el_saldo(self):
        pago = pagos.registrar_pago(empresa=self.empresa, proveedor=self.proveedor, monto=50000, banco="BN")
        pagos.anular_pago(pago=pago, motivo="Monto equivocado", usuario=self.usuario)
        self.proveedor.refresh_from_db()
        pago.refresh_from_db()
        self.assertEqual(self.proveedor.saldo, Decimal("50000"))
        self.assertEqual(pago.estado, PagoProveedor.Estado.ANULADO)
        debe, haber = self.saldo("bancos")
        self.assertEqual(debe, haber)                                       # el banco quedó como estaba
        with self.assertRaises(ValidationError):
            pagos.anular_pago(pago=pago, motivo="otra vez")

    def test_pantalla_de_pagar(self):
        self.client.force_login(self.usuario)
        url = reverse("compras:pagar_proveedor", args=[self.proveedor.pk])
        self.assertContains(self.client.get(url), "50.000")
        r = self.client.post(url, {"monto": "50000", "banco": "DAV", "fecha": ""}, follow=True)
        self.assertContains(r, "PP-00000001")
        self.proveedor.refresh_from_db()
        self.assertEqual(self.proveedor.saldo, 0)
        self.assertContains(self.client.get(reverse("compras:proveedores")), "Ver pagos")


class BancoDeLaCompra(BaseCompras):
    def _compra(self, forma, banco):
        return crear_y_recibir_compra(
            proveedor=self.proveedor, sucursal=self.sucursal, forma_pago=forma, banco=banco, usuario=self.usuario,
            lineas=[{"producto": self.producto, "cantidad": Decimal(1), "costo_unitario": Decimal(1000)}])

    def test_contado_guarda_el_banco_y_credito_no(self):
        self.assertEqual(self._compra("CON", "BN").banco, "BN")
        self.assertEqual(self._compra("CRE", "BN").banco, "")
        self.assertEqual(self._compra("CON", "XXX").banco, "")              # uno que no existe no se guarda

    def test_recibir_mercaderia_manda_el_banco(self):
        import json
        self.client.force_login(self.usuario)
        r = self.client.post(reverse("compras:registrar"), json.dumps({
            "proveedor_id": self.proveedor.pk, "forma_pago": "CON", "banco": "DAV",
            "lineas": [{"producto_id": self.producto.pk, "cantidad": 1, "costo_unitario": 1000}],
        }), content_type="application/json")
        self.assertEqual(r.status_code, 200, r.content)
        from .models import Compra
        self.assertEqual(Compra.objects.latest("id").banco, "DAV")
