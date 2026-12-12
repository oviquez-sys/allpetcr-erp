"""Reclasificar productos con categorías nuevas desde «Completar catálogo».

Caso real del 12/12/2026: Oscar mandó «Reclasificacion_productos_AllPet_12-12.xlsx»
con una hoja «Reclasificación» (Categoría nueva, Mascota nueva) y otra
«Categorías nuevas» (crear y renombrar). Estas pruebas copian esa estructura.
"""
from decimal import Decimal
from io import BytesIO

from django.contrib.auth.models import User
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase
from django.urls import reverse
from openpyxl import Workbook

from core.models import Empresa

from . import completar
from .models import Categoria, Producto

ENCABEZADO = ("SKU", "Producto", "Categoría actual", "Categoría nueva",
              "Mascota actual", "Mascota nueva", "Nota", "¿Listo?")


def _libro(filas, acciones):
    wb = Workbook()
    ws = wb.active
    ws.title = "Cómo usar"
    ws.append(["Instrucciones"])
    r = wb.create_sheet("Reclasificación")
    r.append(list(ENCABEZADO))
    for f in filas:
        r.append(list(f))
    c = wb.create_sheet("Categorías nuevas")
    c.append(["Acción", "Dónde", "Nombre"])
    for a in acciones:
        c.append(list(a))
    b = BytesIO()
    wb.save(b)
    return SimpleUploadedFile("reclasificacion.xlsx", b.getvalue())


class Reclasificar(TestCase):
    def setUp(self):
        self.empresa = Empresa.objects.create(nombre="ALLPETCR.COM")
        self.paseo = Categoria.objects.create(nombre="Paseo", orden=10)
        self.correas = Categoria.objects.create(nombre="Correas", padre=self.paseo)
        self.collares = Categoria.objects.create(nombre="Collares", padre=self.paseo)
        self.ropa = Categoria.objects.create(nombre="Ropa y accesorios", orden=20)
        self.calcetines = Categoria.objects.create(nombre="Calcetines", padre=self.ropa)
        self.juguetes = Categoria.objects.create(nombre="Juguetes", orden=30)
        self.otros_j = Categoria.objects.create(nombre="Otros juguetes", padre=self.juguetes)
        self.correa = self._p("C1", "Correa", self.otros_j)
        self.zapato = self._p("Z1", "Zapatitos", self.otros_j)
        self.heno = self._p("H1", "Heno para conejo", self.otros_j)
        self.duda = self._p("D1", "Correa de cuerda", self.otros_j)
        self.queda = self._p("Q1", "Collar", self.collares)
        User.objects.create_user("oscar", password="x", is_staff=True, is_superuser=True)
        self.client.login(username="oscar", password="x")

    def _p(self, sku, nombre, categoria, mascota=""):
        return Producto.objects.create(empresa=self.empresa, sku=sku, nombre=nombre, categoria=categoria,
                                       mascota=mascota, precio_venta=Decimal("1000"))

    def _archivo(self):
        filas = [
            ("C1", "Correa", "Juguetes > Otros juguetes", "Paseo > Correas", "(vacía)", "Perro", "", ""),
            ("Z1", "Zapatitos", "Juguetes > Otros juguetes", "Ropa y accesorios > Calcetines y zapatos",
             "(vacía)", "", "", ""),
            ("H1", "Heno", "Juguetes > Otros juguetes", "Otras mascotas > Conejos y roedores",
             "(vacía)", "Otros", "", ""),
            ("D1", "Correa de cuerda", "Juguetes > Otros juguetes", "Paseo > Correas",
             "(vacía)", "¿?", "No se sabe si es para perro o gato", ""),
            ("Q1", "Collar", "Paseo > Collares", "(se queda)", "(vacía)", "Perro", "", ""),
        ]
        acciones = [
            ("Crear categoría principal", "(principal)", "Otras mascotas"),
            ("Crear subcategoría", "Otras mascotas", "Conejos y roedores"),
            ("Cambiar nombre", "Ropa y accesorios", "«Calcetines» → «Calcetines y zapatos»"),
        ]
        return _libro(filas, acciones)

    def test_la_vista_previa_no_guarda_nada(self):
        rev = completar.revisar_excel(self.empresa, self._archivo())
        self.assertEqual(rev.errores, [])
        self.assertEqual([a["estado"] for a in rev.acciones], ["crear", "crear", "renombrar"])
        self.assertEqual([p[1] for p in rev.para_revisar], ["D1"])
        self.assertFalse(Categoria.objects.filter(nombre="Otras mascotas").exists())
        self.assertTrue(Categoria.objects.filter(nombre="Calcetines").exists())
        self.correa.refresh_from_db()
        self.assertEqual(self.correa.categoria, self.otros_j)

    def test_confirmar_crea_renombra_y_mueve(self):
        r = self.client.post(reverse("catalogo:completar_subir"), {"archivo": self._archivo()})
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, "Conejos y roedores")
        self.assertContains(r, "No se tocan")
        r = self.client.post(reverse("catalogo:completar_confirmar"), {"firma": r.context["firma"]})
        self.assertEqual(r.status_code, 302)

        otras = Categoria.objects.get(nombre="Otras mascotas")
        self.assertIsNone(otras.padre)
        conejos = Categoria.objects.get(nombre="Conejos y roedores")
        self.assertEqual(conejos.padre, otras)
        self.calcetines.refresh_from_db()
        self.assertEqual(self.calcetines.nombre, "Calcetines y zapatos")

        for p in (self.correa, self.zapato, self.heno, self.duda, self.queda):
            p.refresh_from_db()
        self.assertEqual((self.correa.categoria, self.correa.mascota), (self.correas, "Perro"))
        self.assertEqual(self.zapato.categoria, self.calcetines)          # categoría renombrada
        self.assertEqual((self.heno.categoria, self.heno.mascota), (conejos, "Otros"))
        # «¿?»: ni la categoría ni la mascota se tocan.
        self.assertEqual((self.duda.categoria, self.duda.mascota), (self.otros_j, ""))
        # «(se queda)»: la categoría queda, la mascota sí cambia.
        self.assertEqual((self.queda.categoria, self.queda.mascota), (self.collares, "Perro"))

    def test_subir_dos_veces_no_duplica_categorias(self):
        for _ in range(2):
            r = self.client.post(reverse("catalogo:completar_subir"), {"archivo": self._archivo()})
            self.client.post(reverse("catalogo:completar_confirmar"), {"firma": r.context["firma"]})
        self.assertEqual(Categoria.objects.filter(nombre="Otras mascotas").count(), 1)
        self.assertEqual(Categoria.objects.filter(nombre="Conejos y roedores").count(), 1)
        self.assertFalse(Categoria.objects.filter(nombre="Calcetines").exists())

    def test_categoria_que_no_existe_ni_se_crea_es_error(self):
        filas = [("C1", "Correa", "", "Paseo > Inventada", "", "", "", "")]
        rev = completar.revisar_excel(self.empresa, _libro(filas, []))
        self.assertTrue(rev.errores)
        self.assertEqual(rev.cambios, [])
