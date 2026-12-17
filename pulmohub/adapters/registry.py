from pulmohub.adapters.spirometry import SpirometryAdapter
from pulmohub.adapters.bloodgas import BloodGasAdapter
from pulmohub.adapters.feno import FeNOAdapter
from pulmohub.adapters.cpap import CpapAdapter
from pulmohub.adapters.sleep import SleepAdapter
from pulmohub.adapters.ventilator import VentilatorAdapter
from pulmohub.adapters.dicom_adapter import DicomAdapter

ADAPTERS = [
    SpirometryAdapter(),
    BloodGasAdapter(),
    FeNOAdapter(),
    CpapAdapter(),
    SleepAdapter(),
    VentilatorAdapter(),
    DicomAdapter(),
]

def find_adapter(payload: dict):
    for a in ADAPTERS:
        if a.can_handle(payload):
            return a
    return None
