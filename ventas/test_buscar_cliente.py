"""Buscador de cliente en la caja (15/12/2026).

Pedido de Oscar: en Vender, en vez de la lista desplegable, «una barra de
búsqueda por nombre, teléfono o cualquier otro dato que tenga registrado el
sistema del cliente». La búsqueda corre en el navegador; lo que se fija acá es
que la caja le mande los datos para buscar y que la barra esté.
"""
import json
import re

from django.urls import reverse

from manada.models import Mascota

from .models import Cliente
from .tests import BaseVentas


class BuscadorDeCliente(BaseVentas):
    def _clientes(self):
        self.client.force_login(self.usuario)
        html = self.client.get(reverse("ventas:pos")).content.decode()
        m = re.search(r'<script id="datos-clientes" type="application/json">(.*?)</script>', html, re.S)
        return html, {c["nombre"]: c for c in json.loads(m.group(1))}

    def test_la_caja_manda_telefono_cedula_correo_y_mascotas(self):
        ana = Cliente.objects.create(empresa=self.empresa, nombre="Ana Mora", telefono="8888-1234",
                                     identificacion="1-1111-1111", email="ana@correo.cr")
        Mascota.objects.create(cliente=ana, nombre="Cookie", especie="PER")
        html, clientes = self._clientes()
        c = clientes["Ana Mora"]
        self.assertEqual((c["telefono"], c["identificacion"], c["email"]), ("8888-1234", "1-1111-1111", "ana@correo.cr"))
        self.assertEqual(c["mascotas"], ["Cookie"])
        self.assertIn('id="cliBuscar"', html)
        # El selector sigue: el cobro y las ventas en espera leen su valor.
        self.assertIn('<select id="cliente" hidden', html)

    def test_no_manda_clientes_inactivos_ni_mascotas_de_otro(self):
        Cliente.objects.create(empresa=self.empresa, nombre="Viejo", activo=False)
        beto = Cliente.objects.create(empresa=self.empresa, nombre="Beto")
        _, clientes = self._clientes()
        self.assertNotIn("Viejo", clientes)
        self.assertEqual(clientes["Beto"]["mascotas"], [])
