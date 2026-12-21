from typing import Literal

from pydantic import BaseModel

from fetcher.models import FileType

class HardwareSpecs(BaseModel):
    cpu_cores: int | None
    memory: int | None
    gpu_model: str | None
    gpu_archi: str | None
    gpu_mem: int | None

class MetaSpecs(BaseModel):
    job_id: int
    date_created: str

    class Config:
        extra: Literal["allow"]

class AppSpecs(BaseModel):
    cmd: list[str] | None
    env: dict[str, str] | None

class HandlerSpecs(BaseModel):
    image_url: str
    image_name: str | None
    image_version: str | None
    entrypoint: str | None
    files_down: dict[str, str] | None
    files_up: dict[FileType, str] | None

class JobSpecs(BaseModel):
    app: AppSpecs
    handler: HandlerSpecs
    meta: MetaSpecs
    hardware: HardwareSpecs
