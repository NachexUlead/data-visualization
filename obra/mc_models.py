from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

Identifier = str


class Model(BaseModel):
    model_config = ConfigDict(extra="forbid",str_strip_whitespace=True)


class Work(Model):
    id: str = Field(pattern=r"^[A-Za-z0-9_-]{1,64}$")
    name: str = Field(min_length=1, max_length=160)
    verified: bool = False
    evidence: str = Field(default="", max_length=4000)


class Zone(Model):
    id: str = Field(pattern=r"^[A-Za-z0-9_-]{1,64}$")
    name: str = Field(min_length=1, max_length=160)
    rect: list[float] = Field(default_factory=lambda: [0,0,1,1], min_length=4, max_length=4)

    @model_validator(mode="after")
    def valid_rect(self):
        b=self.rect
        if not all(0<=v<=1 for v in b) or not (b[0]<b[2] and b[1]<b[3]):
            raise ValueError("La zona necesita un rectángulo normalizado con área positiva.")
        return self


class Camera(Model):
    id: str = Field(pattern=r"^[A-Za-z0-9_-]{1,64}$")
    name: str = Field(min_length=1,max_length=160)
    work_id: str
    verified: bool = False
    evidence: str = Field(default="",max_length=4000)
    view_description: str = Field(default="",max_length=4000)
    clock_verified: bool = False
    clock_evidence: str = Field(default="",max_length=4000)
    clock_offset_seconds: float = Field(default=0,ge=-86400,le=86400)
    time_uncertainty_seconds: float = Field(default=0,ge=0,le=3600)
    zones: list[Zone] = Field(default_factory=list,max_length=30)


class Assignment(Model):
    image_id: str
    source_key: str
    camera_id: str
    verified: bool = False
    evidence: str = Field(default="",max_length=4000)
    capture_override: str | None = None

    @model_validator(mode="after")
    def timestamp(self):
        if self.capture_override and datetime.fromisoformat(self.capture_override).tzinfo is None:
            raise ValueError("La hora corregida necesita zona horaria explícita.")
        return self


class Relation(Model):
    id: str = Field(pattern=r"^[A-Za-z0-9_-]{1,64}$")
    from_camera: str
    to_camera: str
    from_zone: str
    to_zone: str
    kind: Literal["overlap","transit"] = "transit"
    min_seconds: float = Field(default=0,ge=0,le=86400)
    max_seconds: float = Field(default=300,ge=0,le=86400)
    verified: bool = False
    evidence: str = Field(default="",max_length=4000)


class MCConfig(Model):
    schema_version: int = 1
    source_root: str
    works: list[Work] = Field(default_factory=list,max_length=100)
    cameras: list[Camera] = Field(default_factory=list,max_length=100)
    assignments: list[Assignment] = Field(default_factory=list,max_length=10000)
    relations: list[Relation] = Field(default_factory=list,max_length=500)

    @model_validator(mode="after")
    def references(self):
        for items in (self.works,self.cameras,self.relations):
            if len({v.id for v in items})!=len(items):raise ValueError("Identificadores repetidos en configuración.")
        if len({v.image_id for v in self.assignments})!=len(self.assignments):raise ValueError("Una fotografía solo puede tener una asignación de cámara activa.")
        works={w.id:w for w in self.works}; cameras={c.id:c for c in self.cameras}
        for w in self.works:
            if w.verified and not w.evidence.strip():raise ValueError("Documenta la verificación de la obra.")
        for c in self.cameras:
            if c.work_id not in works:raise ValueError("La cámara referencia una obra inexistente.")
            if c.verified and not c.evidence.strip():raise ValueError("Documenta cómo identificaste la cámara.")
            if c.clock_verified and not c.clock_evidence.strip():raise ValueError("Documenta la comparación de relojes.")
            if len({z.id for z in c.zones})!=len(c.zones):raise ValueError("Zonas repetidas en una cámara.")
        for a in self.assignments:
            if a.camera_id not in cameras:raise ValueError("Asignación a cámara inexistente.")
            if a.verified and not a.evidence.strip():raise ValueError("Documenta la asignación de la fotografía.")
        for r in self.relations:
            if r.from_camera not in cameras or r.to_camera not in cameras or r.from_camera==r.to_camera:raise ValueError("Una relación multicámara requiere dos cámaras distintas existentes.")
            a,b=cameras[r.from_camera],cameras[r.to_camera]
            if a.work_id!=b.work_id:raise ValueError("Las vistas deben pertenecer a la misma obra.")
            if r.from_zone not in {z.id for z in a.zones} or r.to_zone not in {z.id for z in b.zones}:raise ValueError("La relación necesita zonas existentes.")
            if r.min_seconds>r.max_seconds:raise ValueError("Ventana de tiempos inválida.")
            if r.verified and not r.evidence.strip():raise ValueError("Documenta la relación entre las vistas.")
        return self


class ConfigUpdate(Model):
    config: MCConfig
    expected_revision: str


class Decision(Model):
    status: Literal["confirmed","rejected","uncertain"]
    reviewer: str = Field(min_length=1,max_length=100)
    notes: str = Field(min_length=1,max_length=4000)
    context: str


class ManualPair(Model):
    a: str
    b: str
    reviewer: str = Field(min_length=1,max_length=100)
    notes: str = Field(min_length=1,max_length=4000)
    context: str


class Truth(Model):
    label: str | None = Field(default=None,max_length=100)
    independently_verified: bool = False
    reviewer: str = Field(min_length=1,max_length=100)
    notes: str = Field(min_length=1,max_length=4000)
    context: str
