"""Pantalla «Página web»: qué productos se ven en el sitio (30/11/2026).
Reglas en catalogo/web.py. Solo gerente."""
from urllib.parse import urlencode

from django.contrib import messages
from django.http import JsonResponse
from django.shortcuts import redirect, render
from django.urls import reverse

from core.roles import GERENTE, rol_requerido
from core.tenancy import empresa_actual

from . import web
from .consultas import productos_visibles
from .models import Categoria

TOPE = 250


def _ids(request):
    return [int(x) for x in request.POST.getlist("ids") if str(x).isdigit()]


@rol_requerido(GERENTE)
def pagina_web(request):
    empresa = empresa_actual(request)
    if request.method == "POST":
        accion = request.POST.get("accion")
        if accion == "uno":
            ids = [int(request.POST.get("producto") or 0)]
            publicar = request.POST.get("publicar") == "1"
            n = web.cambiar(empresa, ids, publicar, request.user)
            if request.headers.get("X-Requested-With") == "fetch":
                return JsonResponse({"ok": True, "publicar": publicar, "cambio": n})
        elif accion in ("ocultar", "mostrar"):
            ids = _ids(request)
            n = web.cambiar(empresa, ids, accion == "mostrar", request.user)
            if ids:
                messages.success(request, f"{n} producto{'s' if n != 1 else ''} "
                                          f"{'ahora se ven' if accion == 'mostrar' else 'ya no se ven'} en la web.")
            else:
                messages.warning(request, "No marcaste ningún producto.")
        elif accion == "dejar":
            n = web.dejar_publicado(empresa, _ids(request))
            messages.success(request, f"Listo: {n} producto{'s' if n != 1 else ''} se queda{'n' if n != 1 else ''} en la web.")
        # Vuelve a la misma lista que se estaba viendo.
        return redirect(request.get_full_path())

    q = (request.GET.get("q") or "").strip()
    ver = request.GET.get("ver", "todos")
    cat = request.GET.get("cat") or ""
    base = productos_visibles(empresa, incluir_agotados=True).select_related("categoria__padre")
    todos = list(base)
    revisar = web.por_revisar(todos)
    lista = base
    if cat.isdigit():
        lista = lista.filter(categoria_id__in=[int(cat)] + list(
            Categoria.objects.filter(padre_id=int(cat)).values_list("id", flat=True)))
    if q:
        from .palabras_clave import filtrar
        lista = lista.filter(pk__in=[p.pk for p in filtrar(lista, q)])
    cuenta_si = lista.filter(publicar_web=True).count()
    cuenta_no = lista.filter(publicar_web=False).count()
    if ver == "si":
        lista = lista.filter(publicar_web=True)
    elif ver == "no":
        lista = lista.filter(publicar_web=False)
    lista = list(lista.order_by("-publicar_web" if ver == "todos" else "nombre", "nombre")[:TOPE + 1])
    filtros = {k: v for k, v in {"q": q, "cat": cat, "ver": ver if ver != "todos" else ""}.items() if v}
    return render(request, "catalogo/pagina_web.html", {
        "title": "Página web",
        "revisar": revisar,
        "productos": lista[:TOPE], "hay_mas": len(lista) > TOPE, "tope": TOPE,
        "q": q, "ver": ver, "cat": cat,
        "categorias": Categoria.objects.filter(padre__isnull=True).order_by("orden", "nombre"),
        "cuenta_si": cuenta_si, "cuenta_no": cuenta_no,
        "qs_sin_ver": urlencode({k: v for k, v in filtros.items() if k != "ver"}),
        "accion_url": reverse("catalogo:web") + (f"?{urlencode(filtros)}" if filtros else ""),
    })
