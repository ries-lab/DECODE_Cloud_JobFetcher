from abc import abstractmethod
from collections.abc import Callable
from typing import Any

import docker
import docker.models
import docker.models.containers

from fetcher.models import Status as _Status

class Status:
    def __init__(
        self,
        ping: Callable[[_Status, int | None, str | None], Any],
        *args: list[Any],
        **kwargs: dict[str, Any],
    ): ...
    @abstractmethod
    def update(self) -> None: ...
    @abstractmethod
    def ping(self) -> bool: ...

class ConstantStatus(Status):
    def __init__(
        self,
        status: _Status,
        ping: Callable[[_Status, int | None, str | None], Any],
    ): ...
    def update(self) -> None: ...
    def ping(self) -> bool: ...

class DockerStatus(Status):
    def __init__(
        self,
        container: docker.models.containers.Container,
        ping: Callable[[_Status, int | None, str | None], Any],
        update_on_ping: bool = True,
    ): ...
    @property
    def exited(self) -> bool: ...
    def update(self) -> None: ...
    def ping(self) -> bool: ...
