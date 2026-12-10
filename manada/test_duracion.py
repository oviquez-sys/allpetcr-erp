"""¿Cuánto le dura el saco? y «Avisar hoy» (10/12/2026, manada/duracion.py).

Pedido de Oscar: preguntar en la caja cuánto le dura al cliente el alimento
seco y recordarle por WhatsApp unos 3 días antes de que se le acabe. Lo que
fijan estas pruebas:

- Solo sacos y bolsas de alimento seco: ni latas, ni húmedos, ni snacks.
- Lo dicho en la caja sirve desde la PRIMERA compra y manda sobre el ritmo.
- «Avisar hoy» trae a quien se le acaba en 3 días o menos, con permiso y
  WhatsApp; un toque anota el aviso, abre WhatsApp y ya no vuelve a salir.
- El mensaje dice cuándo se le acaba y NO promete el envío de ₡20.000 (Oscar
  lo dejó para definir después).
- (11/12/2026) Se pregunta ANTES que el cliente: quien no quiere dar datos
  puede dar solo su WhatsApp para el aviso, y queda con permiso SOLO para eso.
"""
import json
from datetime import timedelta
from decimal import Decimal

from django.urls import reverse
from django.utils import timezone

from catalogo.models import Categoria, FichaAlimento, Producto
from inventario.services import registrar_movimiento
from ventas.models import FacturaVenta

from . import duracion
from . import historial as h
from .models import AvisoAlimento, DuracionAlimento
from .test_historial import BaseHistorial


class QueEsUnSaco(BaseHistorial):
    def test_seco_si_lata_humedo_y_snack_no(self):
        self.assertTrue(duracion.es_saco("Alimento", "Alimento seco", None, "Taste of the Wild 2 kg"))
        self.assertTrue(duracion.es_saco("Alimento", "Dietas veterinarias", "seco", "Royal Canin Renal 2 kg"))
        self.assertFalse(duracion.es_saco("Alimento", "Alimento húmedo", None, "Pro Plan 85 g"))
        self.assertFalse(duracion.es_saco("Alimento", "Dietas veterinarias", None, "Hill's i/d lata 156 g"))
        self.assertFalse(duracion.es_saco("Alimento", "Alimento seco", "humedo", "Pouch salmón"))
        self.assertFalse(duracion.es_saco("Snacks y premios", "Snacks y premios", None, "Jerky"))
        self.assertFalse(duracion.es_saco("Acuario", "Alimento para peces", None, "Tetra"))
        self.assertTrue(duracion.producto_es_saco(self.comida))


class LoQueSeDiceEnLaCaja(BaseHistorial):
    def test_se_guarda_solo_lo_que_es_saco_de_esta_venta_y_con_cliente(self):
        f = self.vender(cliente=self.maria, lineas=[{"producto_id": self.comida.pk, "cantidad": 1},
                                                     {"producto_id": self.producto.pk, "cantidad": 1}])
        n = duracion.registrar(factura=f, duraciones={str(self.comida.pk): 30, str(self.producto.pk): 10,
                                                      "999": 20}, usuario=self.usuario)
        self.assertEqual(n, 1)
        d = DuracionAlimento.objects.get()
        self.assertEqual((d.producto, d.dias, d.cliente), (self.comida, 30, self.maria))
        sin = self.vender(lineas=[{"producto_id": self.comida.pk, "cantidad": 1}])
        self.assertEqual(duracion.registrar(factura=sin, duraciones={str(self.comida.pk): 30}), 0)

    def test_dias_fuera_de_rango_no_se_guardan(self):
        f = self.vender(cliente=self.maria, lineas=[{"producto_id": self.comida.pk, "cantidad": 1}])
        self.assertEqual(duracion.registrar(factura=f, duraciones={str(self.comida.pk): 0}), 0)
        self.assertEqual(duracion.registrar(factura=f, duraciones={str(self.comida.pk): 900}), 0)

    def test_desde_la_caja_y_la_sugerencia_de_la_vez_pasada(self):
        self.client.force_login(self.usuario)
        r = self.client.post(reverse("ventas:vender"), content_type="application/json", data=json.dumps({
            "medio_pago": "EFE", "cliente_id": self.maria.pk,
            "lineas": [{"producto_id": self.comida.pk, "cantidad": 1}],
            "duraciones": {str(self.comida.pk): 45}})).json()
        self.assertTrue(r["ok"], r)
        self.assertEqual(DuracionAlimento.objects.get().dias, 45)
        # La próxima vez, otro tamaño de la MISMA fórmula también la propone.
        ficha = FichaAlimento.objects.create(marca="Taste of the Wild", nombre="High Prairie", especie="perro",
                                             tipo="seco", clave="tow-hp")
        Producto.objects.filter(pk=self.comida.pk).update(ficha_alimento=ficha)
        grande = Producto.objects.create(empresa=self.empresa, sku="TOW-12", nombre="Taste of the Wild 12 kg",
                                         precio_venta=Decimal("59900"), categoria=self.comida.categoria,
                                         ficha_alimento=ficha)
        d = self.client.get(reverse("ventas:duracion_previa"),
                            {"cliente": self.maria.pk, "p": f"{grande.pk}"}).json()
        self.assertEqual(d["dias"], {str(grande.pk): 45})

    def test_el_pos_marca_los_sacos(self):
        self.client.force_login(self.usuario)
        html = self.client.get(reverse("ventas:pos")).content.decode()
        self.assertIn('"saco": true', html)
        self.assertIn("¿Le avisamos cuando se le acabe?", html)


class SeLeAcaba(BaseHistorial):
    def test_desde_la_primera_compra_con_lo_que_dijo(self):
        f = self.venta_de_comida(self.maria, hace_dias=10)
        duracion.registrar(factura=FacturaVenta.objects.get(pk=f.pk), duraciones={str(self.comida.pk): 30})
        hoy = timezone.localdate()
        item = h.consumibles(h.compras_de(self.maria), hoy, duracion.declaradas([self.maria.pk])[self.maria.pk])[0]
        self.assertEqual((item.dias_para, item.dias_declarados), (20, 30))

    def test_lo_que_dijo_manda_sobre_el_ritmo(self):
        self.venta_de_comida(self.maria, hace_dias=40)
        f = self.venta_de_comida(self.maria, hace_dias=20)     # ritmo: 20 días
        duracion.registrar(factura=FacturaVenta.objects.get(pk=f.pk), duraciones={str(self.comida.pk): 23})
        item = h.consumibles(h.compras_de(self.maria), timezone.localdate(),
                             duracion.declaradas([self.maria.pk])[self.maria.pk])[0]
        self.assertEqual(item.dias_para, 3)


class AvisarHoy(BaseHistorial):
    def setUp(self):
        super().setUp()
        self.miembro(self.maria)
        f = self.venta_de_comida(self.maria, hace_dias=27)
        duracion.registrar(factura=FacturaVenta.objects.get(pk=f.pk), duraciones={str(self.comida.pk): 30})
        self.client.force_login(self.usuario)

    def test_sale_en_la_lista_con_el_mensaje_listo(self):
        pendientes, _ = h.avisar_hoy(self.empresa)
        self.assertEqual(len(pendientes), 1)
        msg = h.mensaje_recordatorio(self.maria, pendientes[0].consumible)
        self.assertIn("en unos 3 días se le acaba", msg)
        self.assertIn("Taste of the Wild", msg)
        self.assertNotIn("20.000", msg)
        r = self.client.get(reverse("manada:avisar"))
        self.assertContains(r, "María Rodríguez Solís")
        self.assertContains(r, "Enviar")
        self.assertNotContains(r, "Recordatorio(")      # la lista no se cuela en el aviso de duplicados

    def test_un_toque_anota_abre_whatsapp_y_ya_no_sale(self):
        r = self.client.post(reverse("manada:avisado"), {"cliente": self.maria.pk, "clave": f"P{self.comida.pk}"})
        self.assertEqual(r.status_code, 302)
        self.assertTrue(r["Location"].startswith("https://wa.me/50688881234?text="))
        self.assertEqual(AvisoAlimento.objects.count(), 1)
        pendientes, enviados = h.avisar_hoy(self.empresa)
        self.assertEqual((len(pendientes), len(enviados)), (0, 1))
        r = self.client.post(reverse("manada:avisado"), {"cliente": self.maria.pk, "clave": f"P{self.comida.pk}"})
        self.assertEqual(r["Location"], reverse("manada:avisar"))     # no se manda dos veces

    def test_sin_permiso_no_sale(self):
        self.maria.manada.acepta_promociones = False
        self.maria.manada.save()
        self.assertEqual(h.avisar_hoy(self.empresa)[0], [])

    def test_todavia_falta_no_sale(self):
        DuracionAlimento.objects.update(dias=60)
        self.assertEqual(h.avisar_hoy(self.empresa)[0], [])

    def test_el_inicio_lo_avisa(self):
        from django.core.cache import cache
        cache.clear()
        r = self.client.get(reverse("core:dashboard"))
        self.assertContains(r, "Hoy hay que avisarle a 1 cliente")

    def test_el_correo_del_resumen_diario_trae_la_lista(self):
        from django.core import mail
        from django.core.management import call_command
        call_command("reporte_diario", destinatarios="dueno@allpetcr.com", stdout=open("/dev/null", "w"))
        self.assertIn("María Rodríguez Solís", mail.outbox[-1].body)
        self.assertIn("Avisar hoy", mail.outbox[-1].body)


class AvisoSinDarDatos(BaseHistorial):
    """11/12/2026. Oscar: «hay clientes que no quieren dar datos y por ende no
    me da la opción». El aviso se ofrece antes de pedir el cliente."""

    def setUp(self):
        super().setUp()
        self.client.force_login(self.usuario)

    def avisar(self, **datos):
        return self.client.post(reverse("ventas:aviso_alimento"), content_type="application/json",
                                data=json.dumps(datos)).json()

    def test_solo_con_el_whatsapp_se_crea_y_queda_con_permiso_solo_del_aviso(self):
        r = self.avisar(telefono="70001122")
        self.assertTrue(r["ok"], r)
        self.assertTrue(r["nuevo"])
        from ventas.models import Cliente
        c = Cliente.objects.get(pk=r["cliente"]["id"])
        self.assertEqual((c.nombre, c.telefono), ("Cliente sin nombre (7000-1122)", "7000-1122"))
        self.assertTrue(c.acepta_avisos_alimento)
        self.assertIsNotNone(c.avisos_alimento_en)
        self.assertFalse(hasattr(c, "manada"))          # no es miembro ni acepta promociones
        self.assertEqual(h.primer_nombre(c), "")

    def test_el_numero_de_un_cliente_que_ya_existe_lo_reconoce(self):
        r = self.avisar(telefono="+506 8888 1234", nombre="Otra Persona")
        self.assertFalse(r["nuevo"])
        self.assertEqual(r["cliente"]["id"], self.maria.pk)
        self.maria.refresh_from_db()
        self.assertEqual(self.maria.nombre, "María Rodríguez Solís")   # el nombre no se pisa
        self.assertTrue(self.maria.acepta_avisos_alimento)

    def test_con_cliente_elegido_le_pone_el_numero_pero_no_el_de_otro(self):
        from ventas.models import Cliente
        pedro = Cliente.objects.create(empresa=self.empresa, nombre="Pedro Mora")
        r = self.avisar(telefono="7111-2233", cliente_id=pedro.pk)
        self.assertTrue(r["ok"], r)
        pedro.refresh_from_db()
        self.assertEqual(pedro.telefono, "7111-2233")
        r = self.avisar(telefono="8888-1234", cliente_id=pedro.pk)
        self.assertFalse(r["ok"])
        self.assertIn("María", r["error"])

    def test_numero_incompleto_no(self):
        self.assertFalse(self.avisar(telefono="8888")["ok"])

    def test_sin_cliente_la_caja_igual_recibe_los_botones(self):
        d = self.client.get(reverse("ventas:duracion_previa"), {"cliente": "", "p": str(self.comida.pk)}).json()
        self.assertEqual((d["ok"], d["avisa"], d["dias"]), (True, False, {}))
        self.assertIn(30, d["rapidos"])

    def test_si_ya_tiene_permiso_no_se_le_vuelve_a_pedir(self):
        self.miembro(self.maria)
        d = self.client.get(reverse("ventas:duracion_previa"), {"cliente": self.maria.pk, "p": ""}).json()
        self.assertEqual((d["avisa"], d["telefono"]), (True, "8888-1234"))

    def test_sale_en_avisar_hoy_con_un_saludo_sin_nombre(self):
        r = self.avisar(telefono="70001122")
        from ventas.models import Cliente
        c = Cliente.objects.get(pk=r["cliente"]["id"])
        f = self.venta_de_comida(c, hace_dias=27)
        duracion.registrar(factura=FacturaVenta.objects.get(pk=f.pk), duraciones={str(self.comida.pk): 30})
        pendientes, _ = h.avisar_hoy(self.empresa)
        self.assertEqual([p.cliente for p in pendientes], [c])
        msg = h.mensaje_recordatorio(c, pendientes[0].consumible)
        self.assertTrue(msg.startswith("Hola, ¿cómo está?"), msg)

    def test_la_caja_pregunta_antes_que_el_cliente(self):
        html = self.client.get(reverse("ventas:pos")).content.decode()
        cobrar = html[html.index("async function cobrar("):]
        self.assertLess(cobrar.index("faltaDuracion()"), cobrar.index("faltaCliente()"))
        self.assertIn("No quiere aviso", html)


class AvisarHoySoloSacos(BaseHistorial):
    """11/12/2026. Oscar: «eran recordatorios viejos pero de alimentos
    húmedos». Avisar hoy = solo alimento seco, y nada que se acabó hace
    semanas."""

    def setUp(self):
        super().setUp()
        self.miembro(self.maria)
        humedo = Categoria.objects.create(nombre="Alimento húmedo", padre=self.comida.categoria.padre, orden=12)
        self.lata = Producto.objects.create(empresa=self.empresa, sku="WAL-85", nombre="Waldo Alimento Húmedo Gato 85 g",
                                            precio_venta=Decimal("990"), impuesto=self.iva, categoria=humedo,
                                            mascota="Gato")
        registrar_movimiento(producto=self.lata, bodega=self.bodega, tipo="INI", cantidad=Decimal("20"),
                             costo_unitario=Decimal("500"), referencia="INI")

    def test_la_lata_no_sale_aunque_tenga_ritmo(self):
        self.venta_de_comida(self.maria, hace_dias=20, producto=self.lata)
        self.venta_de_comida(self.maria, hace_dias=10, producto=self.lata)      # ritmo 10: se acaba hoy
        self.assertTrue([r for r in h.recordatorios(self.empresa, dias=3) if r.consumible.producto == self.lata])
        self.assertEqual(h.avisar_hoy(self.empresa)[0], [])

    def test_lo_que_se_acabo_hace_semanas_no_sale(self):
        f = self.venta_de_comida(self.maria, hace_dias=50)
        duracion.registrar(factura=FacturaVenta.objects.get(pk=f.pk), duraciones={str(self.comida.pk): 30})
        self.assertEqual(h.avisar_hoy(self.empresa)[0], [])          # se acabó hace 20 días

    def test_el_saco_si(self):
        f = self.venta_de_comida(self.maria, hace_dias=28)
        duracion.registrar(factura=FacturaVenta.objects.get(pk=f.pk), duraciones={str(self.comida.pk): 30})
        self.assertEqual(len(h.avisar_hoy(self.empresa)[0]), 1)


class SegunSusCompras(BaseHistorial):
    """11/12/2026. Oscar: «el sistema también puede llevar un control de cada
    cuánto compra el cliente el alimento y automatizarlo». Desde la segunda
    compra la caja propone cuánto le dura, medido."""

    def test_desde_la_segunda_compra_propone_lo_medido(self):
        self.assertEqual(duracion.segun_compras(self.maria, [self.comida]), {})      # nunca compró
        self.venta_de_comida(self.maria, hace_dias=35)                               # 2 kg hace 35 días
        self.assertEqual(duracion.segun_compras(self.maria, [self.comida]), {self.comida.pk: 35})

    def test_otro_tamano_de_la_misma_formula_se_escala_en_kilos(self):
        ficha = FichaAlimento.objects.create(marca="Taste of the Wild", nombre="High Prairie", especie="perro",
                                             tipo="seco", clave="tow-hp")
        Producto.objects.filter(pk=self.comida.pk).update(ficha_alimento=ficha)
        self.comida.refresh_from_db()
        grande = Producto.objects.create(empresa=self.empresa, sku="TOW-6", nombre="Taste of the Wild 6 kg",
                                         precio_venta=Decimal("39900"), categoria=self.comida.categoria,
                                         ficha_alimento=ficha, peso_valor=Decimal("6"), peso_unidad="kg")
        self.venta_de_comida(self.maria, hace_dias=40)                 # 2 kg
        self.venta_de_comida(self.maria, hace_dias=20)                 # 2 kg → 4 kg en 40 días = 0,1 kg/día
        self.assertEqual(duracion.segun_compras(self.maria, [grande]), {grande.pk: 60})

    def test_la_caja_lo_recibe(self):
        self.venta_de_comida(self.maria, hace_dias=30)
        self.client.force_login(self.usuario)
        d = self.client.get(reverse("ventas:duracion_previa"), {"cliente": self.maria.pk, "p": str(self.comida.pk)}).json()
        self.assertEqual(d["segun_compras"], {str(self.comida.pk): 30})
