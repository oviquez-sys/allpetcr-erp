"""Los agotados que ya estaban marcados «No comprar más» pasan a la lista
«No volver a pedir» (11/12/2026), con quién lo decidió, cuándo y su nota.
Solo los avisos abiertos: si el producto volvió a entrar, alguien lo compró
igual y la decisión ya no rige."""
from django.db import migrations


def pasar(apps, schema_editor):
    Agotamiento = apps.get_model("inventario", "Agotamiento")
    NoVolverAPedir = apps.get_model("inventario", "NoVolverAPedir")
    for a in Agotamiento.objects.filter(decision="NO", repuesto_en__isnull=True).order_by("fecha"):
        n, creado = NoVolverAPedir.objects.get_or_create(
            producto_id=a.producto_id, defaults={"nota": a.nota, "decidido_por_id": a.decidido_por_id})
        if creado and a.decidido_en:
            NoVolverAPedir.objects.filter(pk=n.pk).update(decidido_en=a.decidido_en)


class Migration(migrations.Migration):
    dependencies = [("inventario", "0011_no_volver_a_pedir")]
    operations = [migrations.RunPython(pasar, migrations.RunPython.noop)]
