import os
from io import BytesIO
from pathlib import Path
from uuid import uuid4

from fastapi import APIRouter, FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse, Response
from pydantic import BaseModel, Field

from .analysis import active_links, active_run, inventory, measurements, sample_context, target_classes
from .drive import DriveError
from .sources import open_source
from .storage import annotation_matches, read_json, settings, source_file, source_key

NO_STORE = {"Cache-Control": "no-store", "X-Content-Type-Options": "nosniff"}


def timeline_for(c):
    """Read the existing inventory/results without running analysis or association."""
    inv = inventory(c)
    run, sample_error = None, None
    if (c["out"] / "sample.json").exists():
        try:
            sample, _ = sample_context(c)
            run = active_run(c, sample)
        except ValueError as exc:
            sample_error = str(exc)
    images = {}
    if run:
        for image_id, result in run["images"].items():
            images[image_id] = {
                "processed_at": result.get("processed_at", run.get("processed_at")),
                "boxes": [{key: box[key] for key in ("id", "class", "score", "box")}
                          for box in result["boxes"]],
            }
    filters = None
    if run:
        from .detection_filters import evaluate
        from .passing_vehicles import load as load_passing
        from .backhoe_veto import load as load_backhoes
        try:
            vehicles, vehicle_info = load_passing(c, inv["entries"])
        except (ValueError, OSError):
            vehicles, vehicle_info = {}, None
        for image_id, boxes in vehicles.items():
            if image_id in images:
                # Capa auxiliar aparte: nunca se mezcla con las cajas de maquinaria.
                images[image_id]["passing_vehicles"] = [{key: b[key] for key in ("id", "coco_class", "score", "box")}
                                                        for b in boxes]
        try:
            backhoes, backhoe_info = load_backhoes(c, inv["entries"])
        except (ValueError, OSError):
            backhoes, backhoe_info = {}, None
        try:
            labels = evaluate(inv["entries"], images, c.get("detection_filters"), vehicles, backhoes)
        except ValueError as exc:
            labels = {"configured": False, "error": str(exc), "images": {}}
        # Boxes only carry a label when a filter is configured, so older setups are untouched.
        for image_id, value in labels["images"].items():
            result = images[image_id]
            result["view_id"] = value["view_id"]
            for box in result["boxes"]:
                box["filter"] = value["boxes"][box["id"]]
        filters = {key: value for key, value in labels.items() if key != "images"}
        filters["passing_vehicles_layer"] = vehicle_info
        filters["backhoe_layer"] = backhoe_info
    return {
        "inventory": inv,
        "sample_error": sample_error,
        "detection": None if not run else {
            "parameters": run["parameters"], "processed_at": run.get("processed_at"), "images": images,
            "signature": run.get("signature"), "sample_id": run.get("sample_id"),
            "filters": filters,
        },
    }


def state_for(c):
    inv = inventory(c)
    sample, review, run, links = {"entries": []}, {}, None, []
    sample_error = None
    if (c["out"] / "sample.json").exists():
        try:
            sample, review = sample_context(c)
            run = active_run(c, sample)
            links = active_links(c, sample, review, run)
        except ValueError as exc:
            sample_error = str(exc)
    annotations = {}
    classes = set(target_classes(review))
    for e in sample["entries"]:
        gt = read_json(c["out"] / "annotations" / f"{e['id']}.json")
        if gt and annotation_matches(gt, e) and classes == set(gt.get("boxes_by_class", [gt.get("class")])):
            annotations[e["id"]] = gt
    for link in links:
        link["review"] = read_json(c["out"] / "link-reviews" / f"{link['id']}.json")
    return {"inventory": inv, "sample": sample, "sample_error": sample_error, "review": review, "run": run,
            "links": links, "annotations": annotations, "metrics": measurements(c, sample, run, links)}


class DetailSearch(BaseModel):
    box: list[float] = Field(min_length=4, max_length=4)
    note: str = Field(default="", max_length=300)


class DetailMember(BaseModel):
    image_id: str = Field(min_length=1, max_length=64)
    detection_id: str = Field(min_length=1, max_length=16)


class UnitConfirmation(BaseModel):
    members: list[DetailMember] = Field(min_length=1, max_length=200)
    unit_id: str = Field(min_length=1, max_length=60)
    evidence: str = Field(min_length=3, max_length=1000)


def create_app(config_path=None, *, machinery_config=None, obras=None, api_prefix="/api", serve_frontend=True):
    app = FastAPI(title="Obra en el Tiempo", version="0.1.0", openapi_url="/openapi.json" if serve_frontend else None)
    api = APIRouter(prefix=api_prefix)
    def config():
        return settings(config_path or os.environ.get("OBRA_CONFIG", "config.local.json"))

    @app.exception_handler(DriveError)
    async def remote_error(request, exc):
        return JSONResponse(status_code=exc.status, content={"detail": str(exc)}, headers=NO_STORE)

    @app.exception_handler(ValueError)
    async def invalid(request, exc):
        return JSONResponse(status_code=409, content={"detail": str(exc)})

    @app.middleware("http")
    async def local_writes(request: Request, call_next):
        origin = request.headers.get("origin")
        if request.method not in {"GET", "HEAD", "OPTIONS"} and origin and origin not in {"http://127.0.0.1:4200", "http://localhost:4200", "http://127.0.0.1:8000", "http://localhost:8000"}:
            return JSONResponse(status_code=403, content={"detail": "Origen no permitido para escritura local."})
        return await call_next(request)

    @api.get("/state")
    def state():
        return state_for(config())

    @api.get("/timeline")
    def timeline():
        c = config()
        payload = timeline_for(c)
        from .temporal import view_key
        images = (payload["detection"] or {}).get("images", {})
        payload["capture_views"] = {
            entry["id"]: ":".join(view_key(entry, images.get(entry["id"], {})))
            for entry in payload["inventory"]["entries"]
        }
        payload["obra_name"] = c.get("obra_name")
        if obras is not None or c.get("obra_name"):
            payload["obras_available"] = True
        if machinery_config:
            payload["machinery_available"] = True
        return JSONResponse(payload, headers=NO_STORE)

    @api.get("/temporal")
    def temporal(before: str, after: str, rotation: int = 0):
        from .temporal import compare, view_key

        c = config()
        payload = timeline_for(c)
        entries = {entry["id"]: entry for entry in payload["inventory"]["entries"]}
        images = (payload["detection"] or {}).get("images", {})
        a, b = entries.get(before), entries.get(after)
        if a is None or b is None:
            raise HTTPException(404, "Una de las fotografías no pertenece a esta obra.")
        if rotation not in (0, 180) or not a.get("captured_date") or not b.get("captured_date") or a["captured_date"] >= b["captured_date"]:
            raise ValueError("Selecciona dos fechas distintas en orden cronológico y un giro de 0 o 180 grados.")
        if view_key(a, images.get(before, {})) != view_key(b, images.get(after, {})):
            raise ValueError("Selecciona las dos fotos de la misma cámara o vista.")
        try:
            result = compare(c, a, b, rotation)
        except OSError as exc:
            raise HTTPException(422, "No se pudo leer una de las fotografías originales.") from exc
        return JSONResponse(result, headers=NO_STORE)

    def entry_for(c, image_id):
        entry = next((e for e in inventory(c)["entries"] if e["id"] == image_id), None)
        if not entry:
            raise HTTPException(404, "Fotografía no inventariada.")
        return entry

    @api.get("/images/{image_id}/original")
    def original(image_id: str):
        c = config()
        e = entry_for(c, image_id)
        if e.get("source_type") == "drive_public":
            from .drive import read_image
            content, mime, sha = read_image(c, e)
            return Response(content, media_type=mime, headers=NO_STORE)
        return FileResponse(source_file(c, e), headers=NO_STORE)

    @api.get("/images/{image_id}/dragas/{detection_id}/similar")
    def search_draga(image_id: str, detection_id: str, orden: str = "mixto"):
        from .reid import similar_photos

        result = similar_photos(config(), image_id, detection_id, orden)
        if result is None:
            raise HTTPException(404, "La draga seleccionada ya no está en esta colección.")
        return JSONResponse(result, headers=NO_STORE)

    @api.get("/unidades")
    def list_units():
        """Unidades confirmadas y estancias seguidas foto a foto de esta colección."""
        from .units import units

        try:
            return JSONResponse(units(config()), headers=NO_STORE)
        except ValueError as error:
            raise HTTPException(409, str(error)) from error

    @api.get("/images/{image_id}/dragas/{detection_id}/recorte")
    def draga_crop(image_id: str, detection_id: str):
        """Recorte de la draga orientado como la máquina, para marcar un detalle."""
        from .reid import gallery
        from .unit_detail import upright_crop

        c = config()
        run, observations = gallery(c, ("draga", "vagoneta"))
        found = next(((e, sha, b) for e, sha, b in observations if e["id"] == image_id and b["id"] == detection_id), None)
        if not found:
            raise HTTPException(404, "La draga seleccionada ya no está en esta colección.")
        crop = upright_crop(c, run, *found)
        crop.thumbnail((960, 960))
        buffer = BytesIO()
        crop.save(buffer, "JPEG", quality=88)
        return Response(buffer.getvalue(), media_type="image/jpeg", headers=NO_STORE)

    @api.post("/images/{image_id}/dragas/{detection_id}/detalle")
    def draga_detail(image_id: str, detection_id: str, body: DetailSearch):
        from .unit_detail import search

        result = search(config(), image_id, detection_id, body.box, body.note)
        if result is None:
            raise HTTPException(404, "La draga seleccionada ya no está en esta colección.")
        return JSONResponse(result, headers=NO_STORE)

    @api.post("/images/{image_id}/dragas/{detection_id}/confirmar")
    def draga_confirm(image_id: str, detection_id: str, body: UnitConfirmation):
        from .unit_detail import confirm

        members = [m.model_dump() for m in body.members]
        return JSONResponse(confirm(config(), image_id, detection_id, members, body.unit_id, body.evidence), headers=NO_STORE)

    @api.get("/images/{image_id}/preview")
    def preview(image_id: str):
        from PIL import Image, ImageOps, UnidentifiedImageError
        c = config()
        e = entry_for(c, image_id)
        if e.get("source_type") == "drive_public":
            try:
                with open_source(c, e) as (source, sha), Image.open(source) as raw:
                    image = ImageOps.exif_transpose(raw).convert("RGB")
                    image.thumbnail((1600, 1600))
                    with BytesIO() as output:
                        image.save(output, quality=88, format="JPEG")
                        return Response(output.getvalue(), media_type="image/jpeg", headers=NO_STORE)
            except (OSError, UnidentifiedImageError, Image.DecompressionBombError) as exc:
                raise HTTPException(422, "No se pudo interpretar la fotografía de Drive.") from exc
        source = source_file(c, e)
        dest = c["out"] / "previews" / f"{e['sha256']}.jpg"
        if not dest.exists():
            try:
                with Image.open(source) as raw:
                    image = ImageOps.exif_transpose(raw).convert("RGB")
                    image.thumbnail((1600, 1600))
                    dest.parent.mkdir(parents=True, exist_ok=True)
                    # Escribe aparte y renombra: dos pedidos a la vez no sirven un archivo a medias.
                    partial = dest.with_name(f"{dest.stem}.{uuid4().hex}.part")
                    try:
                        image.save(partial, quality=88, format="JPEG")
                        partial.replace(dest)
                    finally:
                        partial.unlink(missing_ok=True)
            except (OSError, UnidentifiedImageError, Image.DecompressionBombError) as exc:
                raise HTTPException(422, f"No se pudo leer la imagen: {exc}") from exc
        return FileResponse(dest, media_type="image/jpeg", headers={"Cache-Control": "no-store"})

    app.include_router(api)
    if serve_frontend:
        detection_app = create_app(machinery_config or config_path, api_prefix="", serve_frontend=False)
        app.mount("/api/deteccion", detection_app, name="detection")

    if obras is not None:
        # «Obras»: obras ya registradas y un visor por obra en /obras/<obra>/.
        from .obras_api import register as register_obras
        register_obras(app, obras, create_app)

    # Optional single-origin local serving after `npm run build`.
    static = Path(__file__).resolve().parent.parent / "frontend" / "dist" / "obra" / "browser"
    if serve_frontend and static.is_dir():
        from fastapi.staticfiles import StaticFiles
        app.mount("/", StaticFiles(directory=static, html=True), name="frontend")
    return app


def _obras_from_env():
    from .obras import Obras
    return Obras.from_env()


app = create_app(machinery_config=os.environ.get("OBRA_MACHINERY_CONFIG"), obras=_obras_from_env())
