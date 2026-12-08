"""Read-only catalog and ASGI views for registered works."""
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
    @app.get("/api/obras")
    def list_obras():
        return _json({"obras": obras.list()})

    @app.get("/obras/{slug}", include_in_schema=False)
    def obra_root(slug: str):
        return RedirectResponse(f"/obras/{slug}/")

    app.mount("/obras/{slug}", ObraApps(obras, factory), name="obras")
