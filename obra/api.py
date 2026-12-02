import os
from io import BytesIO
from pathlib import Path
from uuid import uuid4

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse, Response
from pydantic import BaseModel, Field, model_validator

from .analysis import active_links, active_run, inventory, measurements, sample_context, target_classes
from .drive import DriveError
from .sources import open_source
from .storage import annotation_matches, now, read_json, settings, source_file, source_key, write_json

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


class Annotation(BaseModel):
    source_sha256: str | None = None
    source_key: str | None = None
    class_name: str | None = None
    boxes: list[list[float]] | None = Field(default=None, max_length=200)
    boxes_by_class: dict[str, list[list[float]]] | None = None
    complete: bool = False
    reviewer: str = Field(min_length=1, max_length=100)
    notes: str = Field(default="", max_length=4000)

    @model_validator(mode="after")
    def valid_boxes(self):
        groups = self.boxes_by_class
        if groups is None:
            if not self.class_name or self.boxes is None:
                raise ValueError("Indica class_name y boxes, o boxes_by_class.")
            groups = {self.class_name: self.boxes}
        elif not groups or self.class_name is not None or self.boxes is not None:
            raise ValueError("Envía solo boxes_by_class para anotar varias clases.")
        for boxes in groups.values():
            if len(boxes) > 200:
                raise ValueError("Máximo de 200 cajas por clase.")
            for b in boxes:
                if len(b) != 4 or not all(0 <= v <= 1 for v in b) or not (b[0] < b[2] and b[1] < b[3]):
                    raise ValueError("Cada caja debe ser [x1,y1,x2,y2], normalizada, finita y con área positiva.")
        return self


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


class LinkReview(BaseModel):
    verdict: str = Field(pattern="^(correct|incorrect|uncertain)$")
    reviewer: str = Field(min_length=1, max_length=100)
    notes: str = Field(min_length=1, max_length=4000)


def create_app(config_path=None, *, pilot_config=None, obras=None):
    app = FastAPI(title="Obra en el Tiempo", version="0.1.0")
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

    @app.get("/api/state")
    def state():
        return state_for(config())

    @app.get("/api/timeline")
    def timeline():
        c = config()
        payload = timeline_for(c)
        payload["obra_name"] = c.get("obra_name")
        if obras is not None or c.get("obra_name"):
            payload["obras_available"] = True
        if pilot_config:
            payload["pilot_available"] = True
        return JSONResponse(payload, headers=NO_STORE)

    @app.get("/api/activity")
    def activity(min_score: float | None = None, gap_minutes: int | None = None, include_filtered: bool = False):
        from .activity import activity_for
        return JSONResponse(activity_for(config(), min_score, gap_minutes, include_filtered), headers=NO_STORE)

    @app.get("/api/activity.csv")
    def activity_export(min_score: float | None = None, gap_minutes: int | None = None, include_filtered: bool = False):
        from .activity import activity_csv, activity_for
        body = activity_csv(activity_for(config(), min_score, gap_minutes, include_filtered))
        return Response(body, media_type="text/csv; charset=utf-8", headers={
            **NO_STORE, "Content-Disposition": 'attachment; filename="actividad-maquinaria.csv"'})

    from .daily_report import register as register_daily_report
    register_daily_report(app, config)
    from .heatmap import register as register_heatmap
    register_heatmap(app, config)
    from .weekly_report import register as register_weekly_report
    register_weekly_report(app, config)
    from .review_queue import register as register_review_queue
    register_review_queue(app, config)
    from .timelapse import register as register_timelapse
    register_timelapse(app, config)

    def entry_for(c, image_id):
        entry = next((e for e in inventory(c)["entries"] if e["id"] == image_id), None)
        if not entry:
            raise HTTPException(404, "Fotografía no inventariada.")
        return entry

    @app.get("/api/images/{image_id}/original")
    def original(image_id: str):
        c = config()
        e = entry_for(c, image_id)
        if e.get("source_type") == "drive_public":
            from .drive import read_image
            content, mime, sha = read_image(c, e)
            return Response(content, media_type=mime, headers=NO_STORE)
        return FileResponse(source_file(c, e), headers=NO_STORE)

    @app.get("/api/images/{image_id}/dragas/{detection_id}/similar")
    def search_draga(image_id: str, detection_id: str, orden: str = "mixto"):
        from .reid import similar_photos

        result = similar_photos(config(), image_id, detection_id, orden)
        if result is None:
            raise HTTPException(404, "La draga seleccionada ya no está en esta colección.")
        return JSONResponse(result, headers=NO_STORE)

    @app.get("/api/unidades")
    def list_units():
        """Unidades confirmadas y estancias seguidas foto a foto de esta colección."""
        from .units import units

        try:
            return JSONResponse(units(config()), headers=NO_STORE)
        except ValueError as error:
            raise HTTPException(409, str(error)) from error

    @app.get("/api/images/{image_id}/dragas/{detection_id}/recorte")
    def draga_crop(image_id: str, detection_id: str):
        """Recorte de la draga orientado como la máquina, para marcar un detalle."""
        from .reid import gallery
        from .unit_detail import upright_crop

        c = config()
        run, observations = gallery(c)
        found = next(((e, sha, b) for e, sha, b in observations if e["id"] == image_id and b["id"] == detection_id), None)
        if not found:
            raise HTTPException(404, "La draga seleccionada ya no está en esta colección.")
        crop = upright_crop(c, run, *found)
        crop.thumbnail((960, 960))
        buffer = BytesIO()
        crop.save(buffer, "JPEG", quality=88)
        return Response(buffer.getvalue(), media_type="image/jpeg", headers=NO_STORE)

    @app.post("/api/images/{image_id}/dragas/{detection_id}/detalle")
    def draga_detail(image_id: str, detection_id: str, body: DetailSearch):
        from .unit_detail import search

        result = search(config(), image_id, detection_id, body.box, body.note)
        if result is None:
            raise HTTPException(404, "La draga seleccionada ya no está en esta colección.")
        return JSONResponse(result, headers=NO_STORE)

    @app.post("/api/images/{image_id}/dragas/{detection_id}/confirmar")
    def draga_confirm(image_id: str, detection_id: str, body: UnitConfirmation):
        from .unit_detail import confirm

        members = [m.model_dump() for m in body.members]
        return JSONResponse(confirm(config(), image_id, detection_id, members, body.unit_id, body.evidence), headers=NO_STORE)

    @app.get("/api/images/{image_id}/preview")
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

    @app.put("/api/annotations/{image_id}")
    def annotate(image_id: str, annotation: Annotation):
        c = config()
        sample, review = sample_context(c)
        e = next((e for e in sample["entries"] if e["id"] == image_id), None)
        if not e:
            raise HTTPException(404, "La imagen no pertenece a la muestra actual.")
        annotated_classes = set(annotation.boxes_by_class or [annotation.class_name])
        if ((annotation.source_key or annotation.source_sha256) != source_key(e)
                or annotated_classes != set(target_classes(review))):
            raise HTTPException(409, "La imagen o la clase cambió; recarga antes de guardar.")
        with open_source(c, e) as (source, actual_sha):
            value = {**annotation.model_dump(exclude={"class_name"}, exclude_none=True),
                     "source_key": source_key(e), "source_sha256": actual_sha,
                     "image_id": image_id, "reviewed_at": now()}
            if annotation.class_name:
                value["class"] = annotation.class_name
        write_json(c["out"] / "annotations" / f"{image_id}.json", value)
        return value

    @app.put("/api/links/{link_id}")
    def review_link(link_id: str, vote: LinkReview):
        c = config()
        state = state_for(c)
        link = next((v for v in state["links"] if v["id"] == link_id), None)
        if not link:
            raise HTTPException(404, "Hipótesis ausente o invalidada por un cambio de muestra o modelo.")
        value = {**vote.model_dump(), "link_id": link_id, "reviewed_at": now()}
        write_json(c["out"] / "link-reviews" / f"{link_id}.json", value)
        return value

    from .mc_api import router
    app.include_router(router(config))

    if pilot_config:
        @app.get("/maquinaria", include_in_schema=False)
        def machinery_root():
            return RedirectResponse("/maquinaria/")

        app.mount("/maquinaria", create_app(pilot_config), name="machinery")

    if obras is not None:
        # «Obras»: asistente de obra nueva y un visor por obra en /obras/<obra>/.
        from .obras_api import register as register_obras
        register_obras(app, obras, create_app)

    # Optional single-origin local serving after `npm run build`.
    static = Path(__file__).resolve().parent.parent / "frontend" / "dist" / "obra" / "browser"
    if static.is_dir():
        from fastapi.staticfiles import StaticFiles
        app.mount("/", StaticFiles(directory=static, html=True), name="frontend")
    return app


def _obras_from_env():
    from .obras import Obras
    return Obras.from_env()


app = create_app(pilot_config=os.environ.get("OBRA_PILOT_CONFIG"), obras=_obras_from_env())
