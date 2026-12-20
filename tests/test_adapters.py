from pulmohub.adapters.spirometry import SpirometryAdapter
from pulmohub.adapters.feno import FeNOAdapter
from pulmohub.adapters.cpap import CpapAdapter

def test_spirometry():
    a = SpirometryAdapter()
    p = {"device_class": "spirometer", "patient": {"mrn": "123"},
         "measurements": {"FVC": 3.2, "FEV1": 2.5, "FEV1_FVC": 0.78}}
    s = a.to_canonical(p)
    assert s.study_type == "spirometry"
    assert len(s.observations) == 3
    assert any(o.loinc == "20150-9" for o in s.observations)

def test_feno():
    a = FeNOAdapter()
    s = a.to_canonical({"device_class": "feno", "feno_ppb": 35, "patient": {"mrn": "456"}})
    assert s.observations[0].value == 35

def test_cpap():
    a = CpapAdapter()
    csv = "spo2,ahi,leak\n94,5.2,12\n93,6.1,15\n"
    s = a.to_canonical({"device_class": "cpap", "csv": csv, "patient": {"mrn": "789"}})
    assert len(s.observations) == 6

def test_device_adapter_is_importable_from_base():
    from pulmohub.adapters.base import DeviceAdapter
    assert DeviceAdapter is not None
