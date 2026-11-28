"""Rutas de la página «Obras»: asistente de obra nueva, avance del análisis y visor por obra."""
from fastapi import Body, HTTPException
from fastapi.responses import JSONResponse, RedirectResponse

NO_STORE = {"Cache-Control": "no-store", "X-Content-Type-Options": "nosniff"}


def _json(value, status=200):
    return JSONResponse(value, status_code=status, headers=NO_STORE)


class ObraApps:
    """ASGI: ``/obras/<obra>/…`` atiende cada obra con su propia configuración, igual que la principal."""

    def __init__(self, obras, factory):
        self.obras, self.factory, self.apps = obras, factory, {}

    async def __call__(self, scope, receive, send):
        slug = scope.get("path_params", {}).get("slug")
        try:
            path = self.obras.config_path(slug)
        except KeyError:
            response = JSONResponse({"detail": "No existe esa obra."}, status_code=404)
            await response(scope, receive, send)
            return
        app = self.apps.get(slug)
        if app is None:
            app = self.apps[slug] = self.factory(str(path))
        await app(scope, receive, send)


def register(app, obras, factory):
    def guard(call, *args):
        try:
            return call(*args)
        except KeyError:
            raise HTTPException(404, "No existe esa obra.") from None

    @app.get("/api/obras")
    def list_obras():
        return _json({"obras": obras.list(), "detector": obras.detector(),
                      "carpetas": [str(r) for r in obras.roots()], "drive_con_clave": bool(obras.api_key)})

    @app.get("/api/obras/carpetas")
    def browse(ruta: str | None = None):
        return _json(obras.browse(ruta))

    @app.get("/api/obras/revisar-carpeta")
    def inspect(ruta: str):
        return _json(obras.inspect(ruta))

    @app.post("/api/obras/revisar-drive")
    def inspect_drive(data: dict = Body(...)):
        return _json(obras.inspect_drive(str(data.get("url") or "")))

    @app.post("/api/obras")
    def create(data: dict = Body(...)):
        return _json(obras.create(data), 201)

    @app.get("/api/obras/{slug}")
    def detail(slug: str):
        return _json(guard(obras.detail, slug))

    @app.put("/api/obras/{slug}")
    def update(slug: str, data: dict = Body(...)):
        return _json(guard(obras.update, slug, data))

    @app.put("/api/obras/{slug}/zonas")
    def zones(slug: str, data: dict = Body(...)):
        return _json(guard(obras.save_zones, slug, data.get("zonas") or {}))

    @app.post("/api/obras/{slug}/analizar")
    def analyze(slug: str):
        return _json(guard(obras.start, slug, "analizar"), 202)

    @app.post("/api/obras/{slug}/leer")
    def reread(slug: str):
        return _json(guard(obras.start, slug, "preparar"), 202)

    @app.post("/api/obras/{slug}/cancelar")
    def cancel(slug: str):
        return _json(guard(obras.cancel, slug))

    @app.delete("/api/obras/{slug}")
    def delete(slug: str):
        return _json(guard(obras.delete, slug))

    @app.get("/obras/{slug}", include_in_schema=False)
    def obra_root(slug: str):
        return RedirectResponse(f"/obras/{slug}/")

    app.mount("/obras/{slug}", ObraApps(obras, factory), name="obras")
