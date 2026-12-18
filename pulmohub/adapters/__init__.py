"""Importing this package registers every built-in adapter."""
from . import csvgeneric, dicomad, edf, gdt, hl7v2  # noqa: F401
from .base import Adapter, AdapterError, ParsedObs, ParsedStudy, ParsedWave, detect, get, names  # noqa: F401
