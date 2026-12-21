import os
import platform
import socket

import psutil
import pynvml
from pydantic import BaseModel


class HostInfo(BaseModel):
    hostname: str


class OSInfo(BaseModel):
    system: str
    release: str
    version: str
    alias: str


class CPUInfo(BaseModel):
    architecture: str
    cores: int
    memory: int


class GPUInfo(BaseModel):
    model: str
    memory: int


class SystemInfo(BaseModel):
    host: HostInfo
    os: OSInfo
    sys: CPUInfo
    gpus: dict[str, GPUInfo]


def collect() -> SystemInfo:
    return SystemInfo(
        host=collect_host(),
        os=collect_os(),
        sys=collect_sys(),
        gpus=collect_gpus(),
    )


def collect_host() -> HostInfo:
    return HostInfo(hostname=socket.gethostname())


def collect_os() -> OSInfo:
    return OSInfo(
        system=platform.system(),
        release=platform.release(),
        version=platform.version(),
        alias=platform.platform(aliased=True),
    )


def collect_sys() -> CPUInfo:
    return CPUInfo(
        architecture=platform.machine(),
        cores=os.cpu_count() or 1,
        memory=psutil.virtual_memory().total >> 20,
    )


def collect_gpus() -> dict[str, GPUInfo]:
    try:
        pynvml.nvmlInit()
    except pynvml.NVMLError:
        return {}

    try:
        gpus = {}
        for index in range(pynvml.nvmlDeviceGetCount()):
            handle = pynvml.nvmlDeviceGetHandleByIndex(index)
            uuid = pynvml.nvmlDeviceGetUUID(handle)
            name = pynvml.nvmlDeviceGetName(handle)
            gpus[uuid.decode() if isinstance(uuid, bytes) else uuid] = GPUInfo(
                model=name.decode() if isinstance(name, bytes) else name,
                memory=int(pynvml.nvmlDeviceGetMemoryInfo(handle).total >> 20),
            )
        return gpus
    finally:
        pynvml.nvmlShutdown()
