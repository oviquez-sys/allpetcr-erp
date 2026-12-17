from decimal import ROUND_HALF_UP, Decimal

from django.conf import settings
from django.db import models

from core.bancos import BANCOS

from catalogo.models import Producto
from core.models import Empresa, Sucursal


class Proveedor(models.Model):
    empresa = models.ForeignKey(Empresa, on_delete=models.PROTECT, related_name="proveedores")
    nombre = models.CharField(max_length=150)
    identificacion = models.CharField(max_length=30, blank=True)
    telefono = models.CharField(max_length=30, blank=True)
    email = models.EmailField(blank=True)
    notas = models.TextField(blank=True)
    # Contacto y entregas (26/11/2026, Excel ENTREGAS_PROVEDORES de Oscar).
    # Se editan en compras:proveedores. Usuarios y contraseñas de los
    # portales NO se guardan aquí a propósito.
    contacto = models.CharField(max_length=100, blank=True, help_text="Con quién se habla")
    razon_social = models.CharField(max_length=150, blank=True, help_text="Nombre de la empresa en la factura")
    cuenta_bancaria = models.CharField(max_length=120, blank=True, help_text="Banco y cuenta IBAN para pagarle")
    direccion_bodega = models.CharField(max_length=250, blank=True)
    catalogo = models.CharField(max_length=300, blank=True, help_text="Enlace o dónde está el catálogo")
    pedidos_en_linea = models.CharField(max_length=300, blank=True, help_text="Enlace para pedir en línea")
    horario_entrega = models.CharField(max_length=300, blank=True, help_text="Lo que dice el proveedor, en palabras")
    # Lo que usa «Reponer» para saber cuándo llega un pedido. Días como en
    # core.MetaNegocio.dias_abiertos: "0" lunes … "6" domingo. Vacío = cualquier día.
    dias_pedido = models.CharField(max_length=7, blank=True, help_text="Días en que se le puede pedir")
    hora_limite = models.TimeField(null=True, blank=True, help_text="Pedir antes de esta hora")
    dias_entrega = models.CharField(max_length=7, blank=True, help_text="Días en que entrega")
    dias_minimos = models.PositiveSmallIntegerField(
        null=True, blank=True, help_text="Días mínimos entre el pedido y la entrega")
    saldo = models.DecimalField(max_digits=12, decimal_places=2, default=0,
                                help_text="Deuda con el proveedor (CxP, denormalizado)")
    activo = models.BooleanField(default=True)
    creado_en = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name_plural = "proveedores"
        ordering = ["nombre"]

    def __str__(self):
        return self.nombre


class Compra(models.Model):
    """Compra a proveedor. Al recibirse entra al inventario (recalcula costo
    promedio) y genera su asiento. Cuenta para el monitor del límite RTS."""

    class Estado(models.TextChoices):
        BORRADOR = "BOR", "Borrador"
        RECIBIDA = "REC", "Recibida"
        ANULADA = "ANU", "Anulada"

    class Pago(models.TextChoices):
        CONTADO = "CON", "Contado (Bancos)"
        CREDITO = "CRE", "Crédito del proveedor (CxP)"

    empresa = models.ForeignKey(Empresa, on_delete=models.PROTECT, related_name="compras")
    sucursal = models.ForeignKey(Sucursal, on_delete=models.PROTECT)
    proveedor = models.ForeignKey(Proveedor, on_delete=models.PROTECT, related_name="compras")
    numero = models.CharField(max_length=20, unique=True)
    factura_proveedor = models.CharField(max_length=40, blank=True, help_text="N.º de factura del proveedor")
    estado = models.CharField(max_length=3, choices=Estado.choices, default=Estado.BORRADOR)
    forma_pago = models.CharField(max_length=3, choices=Pago.choices, default=Pago.CONTADO)
    # De qué banco salió la plata de una compra de CONTADO (16/12/2026,
    # core/bancos.py). Vacío en las viejas y en las de crédito: esas se pagan
    # después con un PagoProveedor, que lleva su propio banco.
    banco = models.CharField("banco del que se pagó", max_length=3, blank=True,
                             choices=BANCOS)
    total = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    # IVA de la factura del proveedor (20/09/2026). Solo en régimen
    # tradicional y solo si la factura es electrónica a nombre de AllPetCR:
    # ese IVA se acredita (se resta del IVA cobrado en ventas) y por eso NO
    # entra al costo del inventario. `total` sigue siendo la suma de las
    # líneas, sin IVA; lo que se le debe o se le paga al proveedor es
    # `total_factura` = total + iva. Sin factura, el IVA va en 0 y el costo se
    # anota con todo incluido: un IVA sin comprobante no se acredita, es costo.
    iva = models.DecimalField(
        "IVA de la factura", max_digits=12, decimal_places=2, default=0,
        help_text="IVA que trae la factura electrónica del proveedor. 0 si no hay factura.",
    )
    # Descuento de la factura (16/10/2026): el que el proveedor pone al pie,
    # sobre el subtotal y ANTES del IVA (p. ej. ₡878 en una compra de Belina:
    # ₡29.260 − ₡878 = ₡28.382, y el 13 % de eso son los ₡3.690 de IVA que
    # traía la factura). `total` ya va con el descuento restado; las líneas
    # guardan su precio de factura y su parte del descuento (LineaCompra.descuento).
    descuento = models.DecimalField(
        "descuento de la factura", max_digits=12, decimal_places=2, default=0,
        help_text="Descuento que trae la factura sobre el subtotal, antes del IVA.",
    )
    usuario = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL)
    creado_en = models.DateTimeField(auto_now_add=True)
    recibida_en = models.DateTimeField(null=True, blank=True)
    motivo_anulacion = models.CharField(max_length=200, blank=True)
    anulada_en = models.DateTimeField(null=True, blank=True)
    anulada_por = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True,
                                    on_delete=models.SET_NULL, related_name="compras_anuladas")

    class Meta:
        verbose_name = "compra"
        verbose_name_plural = "compras"
        ordering = ["-id"]
        indexes = [
            # El monitor del RTS suma las compras recibidas del año en curso;
            # es la consulta del dashboard que más crece con el tiempo.
            models.Index(fields=["recibida_en"], name="compra_recibida_idx"),
            models.Index(fields=["empresa", "estado", "recibida_en"], name="compra_emp_est_rec_idx"),
        ]

    @property
    def total_factura(self):
        """Lo que cobra el proveedor: líneas sin IVA + IVA de la factura."""
        return self.total + self.iva

    def __str__(self):
        return f"{self.numero} — {self.proveedor.nombre} ({self.get_estado_display()})"


class LineaCompra(models.Model):
    compra = models.ForeignKey(Compra, on_delete=models.CASCADE, related_name="lineas")
    producto = models.ForeignKey(Producto, on_delete=models.PROTECT)
    cantidad = models.DecimalField(max_digits=12, decimal_places=2, help_text="Unidades facturadas por el proveedor")
    # Bonificación del proveedor: los "12+1", "100+20" que ofrecen los
    # vendedores. Se guarda aparte de `cantidad` porque las dos cifras cumplen
    # papeles que se contradicen si se mezclan:
    #
    #   - La FACTURA solo reconoce las facturadas. De `cantidad × costo_unitario`
    #     sale `total`, y de ahí el asiento contable y la deuda con el
    #     proveedor. Meter las 13 unidades acá descuadraría los libros contra
    #     la factura que el proveedor va a cobrar.
    #   - La BODEGA recibe las 13. Registrar solo 12 dejaría una unidad
    #     entrando a la tienda sin existir en el sistema.
    #
    # Guardadas por separado, cada número va a donde corresponde y el costo
    # real por unidad sale solo (ver `costo_real_unitario`).
    cantidad_bonificada = models.DecimalField(
        max_digits=12, decimal_places=2, default=0,
        verbose_name="cantidad bonificada",
        help_text="Unidades que el proveedor regala y no factura (el +1 de un 12+1).",
    )
    costo_unitario = models.DecimalField(max_digits=12, decimal_places=2, help_text="Costo facturado por unidad")
    total = models.DecimalField(max_digits=12, decimal_places=2, help_text="Lo que cobra la factura: cantidad × costo_unitario")
    # Su parte del descuento de la factura, repartido según lo que pesa la
    # línea en el subtotal. Se guarda (no se recalcula) para que la anulación,
    # los reportes y el costo de cada unidad usen siempre el mismo número.
    descuento = models.DecimalField(
        "parte del descuento de la factura", max_digits=12, decimal_places=2, default=0,
    )

    class Meta:
        verbose_name = "línea de compra"
        verbose_name_plural = "líneas de compra"
        constraints = [
            # Una línea puede venir SOLO con bonificadas (26/09/2026, compra de
            # Belina): el proveedor manda unidades de regalo de un producto que
            # no facturó. Esas entran a bodega a costo cero y la factura no las
            # cobra. Lo que no puede existir es una línea vacía.
            models.CheckConstraint(condition=models.Q(cantidad__gte=0), name="cantidad_compra_no_negativa"),
            models.CheckConstraint(
                condition=models.Q(cantidad__gt=0) | models.Q(cantidad_bonificada__gt=0),
                name="linea_compra_con_unidades",
            ),
            models.CheckConstraint(
                condition=models.Q(cantidad_bonificada__gte=0), name="bonificada_no_negativa"
            ),
        ]

    def __str__(self):
        if self.cantidad_bonificada:
            return f"{self.cantidad}+{self.cantidad_bonificada} × {self.producto.nombre}"
        return f"{self.cantidad} × {self.producto.nombre}"

    @property
    def cantidad_recibida(self):
        """Lo que de verdad entra a bodega: facturadas más bonificadas."""
        return self.cantidad + self.cantidad_bonificada

    @property
    def costo_real_unitario(self):
        """Lo que costó cada unidad recibida, con la bonificación repartida.

        Es el número que importa para poner precio. En un 12+1 a ₡1.000 el
        costo real no es ₡1.000: son ₡12.000 entre 13 unidades, o sea ₡923,08.
        Tratar la unidad bonificada como "regalo a costo cero" dejaría las
        otras doce valoradas a ₡1.000 y el inventario inflado en ₡1.000 —el
        sistema creería tener ₡13.000 de mercadería habiendo pagado ₡12.000—.
        """
        recibida = self.cantidad_recibida
        if recibida <= 0:
            return Decimal("0")
        # Con el descuento de la factura ya restado: lo que de verdad se pagó.
        return ((self.total - self.descuento) / recibida).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)

    @property
    def descuento_efectivo_pct(self):
        """A cuánto equivale la bonificación como descuento, en porcentaje.

        Un 12+1 NO es 8,33% de descuento (1/12): es 7,69% (1/13), porque el
        descuento se mide sobre lo que recibís, no sobre lo que pagás. La
        diferencia importa al comparar la oferta de un proveedor contra el
        descuento por pronto pago de otro.
        """
        if not self.cantidad_bonificada or self.cantidad_recibida <= 0:
            return Decimal("0")
        return (self.cantidad_bonificada / self.cantidad_recibida * 100).quantize(Decimal("0.01"))


class PagoProveedor(models.Model):
    """Lo que se le paga a un proveedor por compras a crédito (16/12/2026).

    Hasta ese día el ERP sumaba al saldo del proveedor cada compra a crédito
    pero no tenía cómo registrar el pago: «lo que se le debe» solo subía.
    Reglas en compras/pagos.py. No se borra: un pago mal hecho se ANULA y
    queda con quién y por qué."""

    class Estado(models.TextChoices):
        VIGENTE = "VIG", "Vigente"
        ANULADO = "ANU", "Anulado"

    empresa = models.ForeignKey(Empresa, on_delete=models.PROTECT, related_name="pagos_proveedor")
    proveedor = models.ForeignKey(Proveedor, on_delete=models.PROTECT, related_name="pagos")
    numero = models.CharField(max_length=20, unique=True)
    fecha = models.DateField()
    monto = models.DecimalField(max_digits=12, decimal_places=2)
    banco = models.CharField("banco del que salió", max_length=3,
                             choices=BANCOS)
    referencia = models.CharField("comprobante o referencia de la transferencia", max_length=60, blank=True)
    nota = models.CharField(max_length=200, blank=True)
    estado = models.CharField(max_length=3, choices=Estado.choices, default=Estado.VIGENTE)
    usuario = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL,
                                related_name="pagos_proveedor")
    creado_en = models.DateTimeField(auto_now_add=True)
    anulado_por = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL,
                                    related_name="pagos_proveedor_anulados")
    anulado_en = models.DateTimeField(null=True, blank=True)
    motivo_anulacion = models.CharField(max_length=200, blank=True)

    class Meta:
        verbose_name = "pago a proveedor"
        verbose_name_plural = "pagos a proveedores"
        ordering = ["-fecha", "-id"]
        constraints = [models.CheckConstraint(condition=models.Q(monto__gt=0), name="pago_proveedor_positivo")]

    def __str__(self):
        return f"{self.numero} — {self.proveedor} — ₡{self.monto}"
