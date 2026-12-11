"""«Reponer» (26/11/2026): una pantalla para Lo vendido, Qué reponer y Agotados.

Lo que fijan estas pruebas:
- El que rota rápido pide antes que el que no rota, con el mismo mínimo (el
  punto de «Qué reponer» del 05/11).
- Lo que no se vende no se pide, y nunca sale un pedido negativo.
- Los días agotados no bajan la venta por día.
- Con un rango corto (hoy, esta semana un lunes) el «Pedir» usa 30 días.
- «No comprar más» saca el producto de lo que hay que pedir.
- El Excel trae una hoja por proveedor, «Pedir» editable y totales en fórmula.
"""
from datetime import timedelta
from decimal import Decimal
from io import BytesIO

from django.contrib.auth.models import User
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from caja.services import abrir_caja
from catalogo.models import Categoria, Producto
from compras.models import Compra, LineaCompra, Proveedor
from core.models import Empresa, Sucursal
from ventas.models import FacturaVenta
from ventas.services import registrar_venta

from . import reponer
from .models import Agotamiento, Bodega
from .services import registrar_movimiento


class Base(TestCase):
    def setUp(self):
        self.empresa = Empresa.objects.create(nombre="AllPet Test", regimen="RTS")
        self.sucursal = Sucursal.objects.create(empresa=self.empresa, nombre="Principal")
        self.bodega = Bodega.objects.create(sucursal=self.sucursal, nombre="Bodega")
        self.usuario = User.objects.create_user("g", password="x", is_staff=True, is_superuser=True)
        self.categoria = Categoria.objects.create(nombre="Test")
        self.sesion = abrir_caja(sucursal=self.sucursal, usuario=self.usuario, monto_apertura=Decimal("0"))
        self.hoy = timezone.localdate()
        self.hace_un_mes = timezone.now() - timedelta(days=40)

    def producto(self, sku, stock, minimo=2):
        p = Producto.objects.create(
            empresa=self.empresa, sku=sku, nombre=f"Producto {sku}", categoria=self.categoria,
            precio_venta=Decimal("1000"), costo_promedio=Decimal("500"), stock_minimo=Decimal(minimo),
        )
        # Que exista desde antes del rango: si no, los días cuentan desde que se creó.
        Producto.objects.filter(pk=p.pk).update(creado_en=self.hace_un_mes)
        if stock:
            registrar_movimiento(producto=p, bodega=self.bodega, tipo="ENT", cantidad=Decimal(stock),
                                 costo_unitario=Decimal("500"), referencia="carga", usuario=self.usuario)
        p.refresh_from_db()
        return p

    def vender(self, producto, cantidad, hace_dias=0):
        f = registrar_venta(sesion_caja=self.sesion, medio_pago=FacturaVenta.MedioPago.EFECTIVO,
                            usuario=self.usuario,
                            lineas=[{"producto_id": producto.pk, "cantidad": Decimal(cantidad)}])
        if hace_dias:
            FacturaVenta.objects.filter(pk=f.pk).update(creado_en=timezone.now() - timedelta(days=hace_dias))
        return f

    def datos(self, dias=30, **kw):
        return reponer.datos(self.empresa, self.hoy - timedelta(days=dias - 1), self.hoy, **kw)

    def fila(self, sku, **kw):
        return next(f for f in self.datos(**kw)["filas"] if f["producto"].sku == sku)


class CuantoPedir(Base):
    def test_el_que_rota_rapido_pide_antes_con_el_mismo_minimo(self):
        rapido = self.producto("RAPIDO", 80)
        lento = self.producto("LENTO", 20)
        self.vender(rapido, 60, hace_dias=10)   # 2 por día en 30 días; quedan 20 → 10 días
        self.vender(lento, 2, hace_dias=10)
        r, l = self.fila("RAPIDO", ver="vendido"), self.fila("LENTO", ver="vendido")
        self.assertEqual(r["alcanza"], 10)
        self.assertEqual(r["pedir"], 40)        # 2 × 30 − 20
        self.assertEqual(r["estado"], "hay")
        self.assertEqual(l["pedir"], 0)
        # 11/12/2026: «Para pedir» trae TODO lo vendido, de lo más urgente a lo menos.
        self.assertEqual([f["producto"].sku for f in self.datos()["filas"]], ["RAPIDO", "LENTO"])

    def test_pedir_para_45_dias(self):
        p = self.producto("P", 80)
        self.vender(p, 60, hace_dias=10)
        self.assertEqual(self.fila("P", cubrir=45)["pedir"], 70)    # 2 × 45 − 20

    def test_alcanza_poco_es_quedan_pocas(self):
        p = self.producto("URGENTE", 125)
        self.vender(p, 120, hace_dias=5)        # 4 por día; quedan 5
        f = self.fila("URGENTE")
        self.assertEqual(f["estado"], "pocas")
        self.assertEqual(f["alcanza"], 1)

    def test_sin_ventas_no_se_pide_y_nunca_negativo(self):
        self.producto("QUIETO", 1, minimo=5)
        sobra = self.producto("SOBRA", 1000)
        self.vender(sobra, 1)
        self.assertEqual(self.fila("SOBRA", ver="vendido")["pedir"], 0)
        self.assertNotIn("QUIETO", [f["producto"].sku for f in self.datos(ver="vendido")["filas"]])

    def test_los_dias_agotado_no_cuentan(self):
        """Vendió 10 en los primeros 10 días y pasó 20 agotado: vende 1 por
        día, no 10/30. Antes «Qué reponer» lo marcaba pero no lo corregía."""
        p = self.producto("FALTO", 10)
        self.vender(p, 10, hace_dias=25)
        aviso = Agotamiento.objects.get(producto=p)
        Agotamiento.objects.filter(pk=aviso.pk).update(fecha=timezone.now() - timedelta(days=20))
        f = self.fila("FALTO")
        self.assertEqual(f["estado"], "agotado")
        # Unos 9-10 días con existencia de los 30 → ~1 por día; sin corregir sería 0,33.
        self.assertGreater(f["diaria"], Decimal("1"))
        self.assertLess(f["diaria"], Decimal("1.12"))
        self.assertIn(f["pedir"], range(31, 35))

    def test_rango_corto_calcula_con_30_dias(self):
        p = self.producto("P", 80)
        self.vender(p, 58, hace_dias=10)
        self.vender(p, 2)
        d = reponer.datos(self.empresa, self.hoy, self.hoy)
        f = d["filas"][0]
        self.assertTrue(d["base_distinta"])
        self.assertEqual(f["vendidas"], Decimal("2"))        # lo de hoy
        self.assertEqual(f["pedir"], 40)                     # con el ritmo de 30 días

    def test_no_comprar_mas_no_se_pide(self):
        p = self.producto("ADIOS", 3)
        self.vender(p, 3, hace_dias=2)
        from inventario import canasta
        canasta.no_volver_a_pedir(self.empresa, p.pk, usuario=self.usuario, nota="Se vende poco")
        self.assertEqual(self.datos()["filas"], [])
        self.assertEqual(self.fila("ADIOS", ver="vendido")["pedir"], 0)
        self.assertEqual([f["producto"].sku for f in self.datos(ver="no_pedir")["filas"]], ["ADIOS"])
        self.assertEqual(Agotamiento.objects.get(producto=p).decision, Agotamiento.Decision.NO_COMPRAR)

    def test_agotado_sin_ventas_en_el_rango_sigue_para_pedir(self):
        p = self.producto("VIEJO", 1)
        self.vender(p, 1, hace_dias=60)
        self.assertEqual([f["producto"].sku for f in self.datos()["filas"]], ["VIEJO"])
        self.assertEqual(self.datos(ver="vendido")["filas"], [])

    def test_unidad_suelta_dice_cuantas_cajas(self):
        sobre = self.producto("SOBRE", 40)
        caja = self.producto("CAJA", 0)
        Producto.objects.filter(pk=caja.pk).update(unidad_suelta=sobre, unidades_por_empaque=12)
        self.vender(sobre, 30, hace_dias=5)      # 1 por día; quedan 10 → pedir 20
        f = self.fila("SOBRE", ver="vendido")
        self.assertEqual(f["caja"], caja)
        self.assertEqual((f["pedir"], f["cajas"]), (20, 2))


class PantallaYExcel(Base):
    def setUp(self):
        super().setUp()
        self.prov = Proveedor.objects.create(empresa=self.empresa, nombre="Belina")
        self.bel = self.producto("BEL-77", 80)
        compra = Compra.objects.create(empresa=self.empresa, sucursal=self.sucursal, proveedor=self.prov,
                                       numero="OC-1", factura_proveedor="F-9", estado=Compra.Estado.RECIBIDA)
        LineaCompra.objects.create(compra=compra, producto=self.bel, cantidad=Decimal("10"),
                                   costo_unitario=Decimal("700"), total=Decimal("7000"))
        self.otro = self.producto("OTRO", 10)
        self.vender(self.bel, 60, hace_dias=10)
        self.vender(self.otro, 9, hace_dias=3)
        self.client.force_login(self.usuario)

    def test_pantalla(self):
        r = self.client.get(reverse("inventario:reponer"))
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, "Producto BEL-77")
        self.assertContains(r, "Cód. 77")
        self.assertContains(r, "Esta semana")
        # Belina 40 × 700 (última compra) + OTRO 8 × 500 (sin compras: el promedio).
        self.assertEqual(r.context["resumen"]["total"], Decimal("32000"))
        r = self.client.get(reverse("inventario:reponer"), {"proveedor": "Belina"})
        self.assertEqual([f["producto"].sku for f in r.context["filas"]], ["BEL-77"])

    def test_excel_por_proveedor_con_formulas(self):
        from openpyxl import load_workbook

        r = self.client.get(reverse("inventario:reponer_excel"), {"atajo": "30"})
        wb = load_workbook(BytesIO(r.content))
        self.assertEqual(wb.sheetnames, ["Resumen", "Belina", "Sin proveedor"])
        ws = wb["Belina"]
        self.assertEqual((ws["A5"].value, ws["C5"].value), ("77", "Producto BEL-77"))
        self.assertEqual(ws["I5"].value, 40)
        self.assertEqual(ws["J5"].value, 700)
        self.assertEqual(ws["K5"].value, "=IF(ISNUMBER(J5),I5*J5,0)")
        self.assertEqual(ws["I6"].value, "=SUM(I5:I5)")
        res = wb["Resumen"]
        # 10/12/2026: arriba va qué pestaña es y qué trae; la tabla baja una fila.
        self.assertEqual(res["A1"].value, "PARA PEDIR")
        self.assertEqual(res["A6"].value, "Belina")
        self.assertEqual(res["D6"].value, "='Belina'!K6")
        self.assertEqual(res["A8"].value, "TOTAL")


class ConLosDiasDeEntrega(Base):
    """26/11/2026: «quedan pocas» y «Pedir» con lo que tarda cada proveedor."""

    def setUp(self):
        super().setUp()
        self.prov = Proveedor.objects.create(empresa=self.empresa, nombre="Lento", dias_minimos=10,
                                            dias_entrega="0123456")   # todos los días: no depende de hoy
        self.p = self.producto("P", 0)
        from compras.services import crear_y_recibir_compra
        crear_y_recibir_compra(proveedor=self.prov, sucursal=self.sucursal, usuario=self.usuario,
                               lineas=[{"producto": self.p, "cantidad": Decimal("40"), "costo_unitario": Decimal("500")}])
        self.vender(self.p, 30, hace_dias=10)       # 1 por día; quedan 10 → alcanza 10 días

    def test_se_acaba_antes_de_que_llegue(self):
        f = self.fila("P")
        self.assertEqual(f["dias_llegada"], 10)
        self.assertEqual(f["estado"], "pocas")      # con 7 días fijos habría dicho «Hay»
        self.assertEqual(f["pedir"], 30)             # 1 × (30 + 10) − 10

    def test_sin_dias_de_entrega_usa_7(self):
        Proveedor.objects.filter(pk=self.prov.pk).update(dias_minimos=None, dias_entrega="")
        f = self.fila("P", ver="vendido")
        self.assertIsNone(f["llega"])
        self.assertEqual((f["estado"], f["pedir"]), ("hay", 20))


class NoSeVende(Base):
    def test_lo_parado_con_su_valor(self):
        quieto = self.producto("QUIETO", 4)          # costo promedio 500
        vendido = self.producto("VENDE", 4)
        self.vender(vendido, 1, hace_dias=2)
        viejo = self.producto("VIEJO", 2)
        self.vender(viejo, 1, hace_dias=50)
        nuevo = self.producto("NUEVO", 9)
        Producto.objects.filter(pk=nuevo.pk).update(creado_en=timezone.now())   # recién llegado
        d = self.datos(ver="dormido")
        por_sku = {f["producto"].sku: f for f in d["filas"]}
        self.assertEqual(sorted(por_sku), ["QUIETO", "VIEJO"])
        self.assertEqual(por_sku["QUIETO"]["valor"], Decimal("2000"))
        self.assertIsNone(por_sku["QUIETO"]["ultima_venta"])
        self.assertEqual(por_sku["VIEJO"]["dias_sin_vender"], 50)
        self.assertEqual(d["resumen"]["valor"], Decimal("2500"))
        self.client.force_login(self.usuario)
        r = self.client.get(reverse("inventario:reponer"), {"ver": "dormido"})
        self.assertContains(r, "plata parada")
        r = self.client.get(reverse("inventario:reponer_excel"), {"ver": "dormido"})
        from openpyxl import load_workbook
        ws = load_workbook(BytesIO(r.content))["No se vende"]
        self.assertEqual(ws["C5"].value, "Producto QUIETO")
        self.assertEqual(ws["G5"].value, "=E5*F5")


class ExcelDeCadaPestana(Base):
    """10/12/2026: Oscar creyó que el Excel traía siempre lo mismo. Cada pestaña
    arma su propio Excel, con su nombre de archivo, su portada y SOLO las filas
    que se ven en pantalla."""

    def test_cada_pestana_trae_lo_suyo(self):
        from openpyxl import load_workbook
        a = self.producto("AGOT", 3)
        self.vender(a, 3, hace_dias=5)
        b = self.producto("POCAS", 12)
        self.vender(b, 10, hace_dias=5)
        c = self.producto("SOBRA", 100)
        self.vender(c, 1, hace_dias=5)
        self.producto("NOSE", 10)
        e = self.producto("DESC", 2)
        self.vender(e, 2, hace_dias=5)
        self.client.force_login(self.usuario)
        from inventario import canasta
        canasta.no_volver_a_pedir(self.empresa, e.pk)
        esperado = {"pedir": {"AGOT", "POCAS", "SOBRA"}, "no_pedir": {"DESC"}, "dormido": {"NOSE"}}
        nombres = set()
        for ver, skus in esperado.items():
            r = self.client.get(reverse("inventario:reponer_excel"), {"ver": ver, "atajo": "30"})
            nombres.add(r["Content-Disposition"])
            wb = load_workbook(BytesIO(r.content))
            vistos = {row[2].replace("Producto ", "") for ws in wb.worksheets
                      for row in ws.iter_rows(values_only=True)
                      if len(row) > 2 and isinstance(row[2], str) and row[2].startswith("Producto ")}
            self.assertEqual(vistos, skus, ver)
            self.assertEqual(vistos, {f["producto"].sku for f in self.datos(ver=ver)["filas"]}, ver)
            if ver != "dormido":
                self.assertEqual(wb["Resumen"]["A1"].value, reponer.VISTAS[ver].upper())
        self.assertEqual(len(nombres), 3)                    # un nombre de archivo por pestaña
        self.assertIn("para_pedir_", next(n for n in nombres if "para_pedir" in n))

    def test_el_boton_dice_de_que_pestana_es(self):
        self.client.force_login(self.usuario)
        r = self.client.get(reverse("inventario:reponer"), {"ver": "no_pedir"})
        self.assertContains(r, "Excel de «No volver a pedir»")


class CanastaDelPedido(PantallaYExcel):
    """11/12/2026. Oscar: que Reponer funcione «como un carrito de compras»:
    agregar lo que se va a pedir con su cantidad, ver la canasta y sacar el
    Excel de lo elegido, una hoja por proveedor."""

    def poner(self, producto, cantidad, accion="poner", fetch=True):
        extra = {"HTTP_X_REQUESTED_WITH": "fetch"} if fetch else {}
        return self.client.post(reverse("inventario:reponer_canasta"),
                                {"accion": accion, "producto": producto.pk, "cantidad": cantidad,
                                 "volver": "/inventario/reponer/?ver=vendido"}, **extra)

    def test_agregar_cambiar_y_sacar(self):
        from inventario.models import LineaCanasta
        d = self.poner(self.bel, 12).json()
        self.assertEqual((d["ok"], d["cantidad"], d["productos"], d["unidades"]), (True, 12, 1, 12))
        self.poner(self.bel, 20)                                   # agregar de nuevo = cambiar la cantidad
        self.assertEqual(LineaCanasta.objects.get().cantidad, 20)
        self.assertEqual(self.poner(self.bel, 0, accion="quitar").json()["productos"], 0)
        self.assertFalse(self.poner(self.bel, -3).json()["ok"])

    def test_sin_javascript_vuelve_a_la_pantalla(self):
        r = self.poner(self.otro, 5, fetch=False)
        self.assertEqual(r.status_code, 302)
        self.assertEqual(r["Location"], "/inventario/reponer/?ver=vendido")
        r = self.client.post(reverse("inventario:reponer_canasta"),
                             {"accion": "poner", "producto": self.otro.pk, "cantidad": 2, "volver": "https://otro.com/"})
        self.assertEqual(r["Location"], reverse("inventario:reponer"))     # no manda a otro sitio

    def test_la_pestana_canasta_trae_solo_lo_elegido_con_su_cantidad(self):
        self.poner(self.bel, 25)
        filas = self.datos(ver="canasta")["filas"]
        self.assertEqual([(f["producto"].sku, f["pedir"], f["sugerido"]) for f in filas], [("BEL-77", 25, 40)])
        self.assertEqual(filas[0]["subtotal"], Decimal("17500"))
        # Las otras pestañas saben qué ya está en la canasta.
        self.assertEqual(self.fila("BEL-77", ver="pedir")["en_canasta"], 25)
        self.assertIsNone(self.fila("OTRO", ver="pedir")["en_canasta"])
        r = self.client.get(reverse("inventario:reponer"), {"ver": "canasta"})
        self.assertContains(r, "Ya se le pidió")
        self.assertEqual(r.context["grupos"][0]["proveedor"], "Belina")

    def test_el_excel_de_la_canasta_una_hoja_por_proveedor(self):
        from openpyxl import load_workbook
        self.poner(self.bel, 25)
        self.poner(self.otro, 3)
        r = self.client.get(reverse("inventario:reponer_excel"), {"ver": "canasta"})
        self.assertIn("pedido_canasta_", r["Content-Disposition"])
        wb = load_workbook(BytesIO(r.content))
        self.assertEqual(wb.sheetnames, ["Resumen", "Belina", "Sin proveedor"])
        self.assertEqual(wb["Resumen"]["A1"].value, "CANASTA")
        self.assertEqual((wb["Belina"]["C5"].value, wb["Belina"]["I5"].value), ("Producto BEL-77", 25))
        self.assertFalse(wb["Belina"]["L5"].value)         # sin «sugería» (11/12/2026)
        self.assertEqual(wb["Sin proveedor"]["I5"].value, 3)

    def test_ya_se_le_pidio_saca_solo_lo_de_ese_proveedor(self):
        self.poner(self.bel, 25)
        self.poner(self.otro, 3)
        self.client.post(reverse("inventario:reponer_canasta"), {"accion": "sacar", "producto": [self.bel.pk]})
        from inventario import canasta
        self.assertEqual(canasta.cantidades(self.empresa), {self.otro.pk: 3})
        self.client.post(reverse("inventario:reponer_canasta"), {"accion": "sacar"})      # vaciar todo
        self.assertEqual(canasta.cantidades(self.empresa), {})

    def test_cada_fila_trae_su_boton(self):
        r = self.client.get(reverse("inventario:reponer"))
        self.assertContains(r, ">Agregar</button>")
        self.assertContains(r, 'class="rp-btn cn-pill"')

    def test_la_casilla_viene_en_blanco(self):
        """11/12/2026, Oscar: sin cantidad sugerida; la decide quien pide."""
        html = self.client.get(reverse("inventario:reponer")).content.decode()
        self.assertIn('placeholder="Cant."', html)
        self.assertNotIn('name="cantidad" min="1" step="1" inputmode="numeric" required placeholder="Cant."\n                   aria-label="Cuántas pedir" value="40"', html)
        import re
        self.assertEqual(re.findall(r'aria-label="Cuántas pedir" value="(\d+)"', html), [])
        self.poner(self.bel, 25)
        html = self.client.get(reverse("inventario:reponer")).content.decode()
        self.assertEqual(re.findall(r'aria-label="Cuántas pedir" value="(\d+)"', html), ["25"])   # lo que está en la canasta


class UnaSolaListaPorPrioridad(Base):
    """11/12/2026. Oscar: «Ya repuestos» no sirve; «Para pedir» junta lo vendido
    y lo agotado, ordenado por prioridad según lo que queda, y ahí se decide «No
    volver a pedir», que tiene su propia pestaña."""

    def test_orden_agotados_primero_y_despues_lo_que_se_acaba_antes(self):
        agot_lento = self.producto("AGOT-LENTO", 1)
        self.vender(agot_lento, 1, hace_dias=5)
        agot_rapido = self.producto("AGOT-RAPIDO", 20)
        self.vender(agot_rapido, 20, hace_dias=5)
        poco = self.producto("POCO", 12)
        self.vender(poco, 10, hace_dias=5)              # quedan 2: alcanza poco
        mucho = self.producto("MUCHO", 100)
        self.vender(mucho, 10, hace_dias=5)             # quedan 90: alcanza mucho
        self.assertEqual([f["producto"].sku for f in self.datos()["filas"]],
                         ["AGOT-RAPIDO", "AGOT-LENTO", "POCO", "MUCHO"])

    def test_ya_no_hay_pestanas_viejas(self):
        self.assertEqual(list(reponer.VISTAS), ["pedir", "dormido", "no_pedir", "canasta"])
        self.client.force_login(self.usuario)
        r = self.client.get(reverse("inventario:reponer"), {"ver": "historial"})
        self.assertEqual(r.context["ver"], "pedir")

    def test_no_volver_a_pedir_y_volver(self):
        from inventario import canasta
        p = self.producto("X", 1)
        self.vender(p, 1, hace_dias=2)                    # se agota: queda por decidir
        self.client.force_login(self.usuario)
        canasta.poner(self.empresa, p.pk, 5)
        r = self.client.post(reverse("inventario:reponer_canasta"), {"accion": "no_pedir", "producto": p.pk},
                             HTTP_X_REQUESTED_WITH="fetch").json()
        self.assertTrue(r["ok"])
        self.assertEqual(r["productos"], 0)                # salió también de la canasta
        self.assertNotIn("X", [f["producto"].sku for f in self.datos()["filas"]])
        self.client.post(reverse("inventario:reponer_canasta"), {"accion": "volver_pedir", "producto": p.pk})
        self.assertIn("X", [f["producto"].sku for f in self.datos()["filas"]])
        self.assertEqual(Agotamiento.objects.get(producto=p).decision, Agotamiento.Decision.PEDIR)

    def test_agregar_un_agotado_a_la_canasta_es_decidir_que_se_pide(self):
        from inventario import canasta
        from inventario.agotados import por_decidir
        p = self.producto("Y", 1)
        self.vender(p, 1, hace_dias=2)
        self.assertEqual(por_decidir(self.empresa), 1)
        canasta.poner(self.empresa, p.pk, 3, usuario=self.usuario)
        self.assertEqual(por_decidir(self.empresa), 0)


class RevisionDeDiseno(PantallaYExcel):
    """11/12/2026: secciones por urgencia, buscador, filtros en el resumen,
    barra fija de la canasta y un dato por estado."""

    def test_secciones_y_barra(self):
        from inventario import canasta
        r = self.client.get(reverse("inventario:reponer"), {"atajo": "30"})
        html = r.content.decode()
        self.assertIn('data-sec="pocas" open', html)       # Belina: 40 a pedir, quedan pocas
        self.assertIn('id="rpBuscar"', html)
        self.assertIn('data-filtro="agotado"', html)
        self.assertIn('id="cnBarra" href', html)
        barra = html[html.index('id="cnBarra"'):]
        self.assertIn("hidden", barra[:barra.index(">")])           # vacía: la barra no se ve
        canasta.poner(self.empresa, self.bel.pk, 10)
        self.assertEqual(canasta.resumen(self.empresa), {"productos": 1, "unidades": 10, "total": 7000})
        html = self.client.get(reverse("inventario:reponer"), {"atajo": "30"}).content.decode()
        self.assertIn("₡7.000", html)

    def test_cuatro_atajos(self):
        r = self.client.get(reverse("inventario:reponer"))
        self.assertEqual([c for c, _ in r.context["atajos"]], ["semana", "7", "30", "mes"])
        self.assertNotContains(r, ">Mes pasado<")

    def test_el_agotado_dice_hace_cuanto_y_no_repite_ceros(self):
        p = self.producto("SECO", 2)
        self.vender(p, 2, hace_dias=3)
        html = self.client.get(reverse("inventario:reponer"), {"atajo": "30"}).content.decode()
        fila = html[html.index("Producto SECO"):]
        fila = fila[:fila.index('class="it-accion"')]
        self.assertIn("sin existencia", fila)
        self.assertNotIn("alcanza", fila)


class BuscadorConSinonimos(PantallaYExcel):
    """11/12/2026, Oscar: el buscador de Reponer «que entienda sinónimos y
    palabras mal escritas». Los sinónimos viajan en data-etq (las mismas
    etiquetas de la caja); lo mal escrito lo resuelve static/js/buscador.js."""

    def test_cada_fila_trae_sus_etiquetas(self):
        from catalogo.palabras_clave import etiquetas
        html = self.client.get(reverse("inventario:reponer"), {"atajo": "30"}).content.decode()
        self.assertIn(f'data-etq="{etiquetas(self.bel)}"', html)
        self.assertIn("js/buscador.js", html)
