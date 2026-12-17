from abc import ABC, abstractmethod
from pulmohub.models.canonical import CanonicalStudy

class DeviceAdapter(ABC):
    name: str = "base"

    @abstractmethod
    def can_handle(self, payload: dict) -> bool:
        ...

    @abstractmethod
    def to_canonical(self, payload: dict) -> CanonicalStudy:
        ...
