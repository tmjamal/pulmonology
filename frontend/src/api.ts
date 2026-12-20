export interface ConnectedDevice {
  device_id: string;
  display_name: string;
  vendor: string;
  modality_category: string;
  integration_mode: string;
  endpoint_ref: string;
  location_code: string;
  capabilities: string[];
  status: string;
  queue_depth: number;
  last_seen_at?: string | null;
  last_sync_at?: string | null;
}

export interface UnifiedPatientRecord {
  patient_id: string;
  demographics: {
    full_name: string;
    mrn: string;
    age: number;
    sex: string;
    pathway: string;
    home_therapy?: string;
  };
  connected_devices: ConnectedDevice[];
  clinical_diagnostics: Array<{
    id: string;
    type: string;
    performed_at: string;
    ats_ers_grade?: string;
    reference_equation?: string;
    summary: string;
    metrics?: Record<string, number>;
    loop_pdf_ref?: string;
  }>;
  lab_tests: Array<{
    id: string;
    panel: string;
    collected_at: string;
    status: string;
    values: Record<string, number | string>;
  }>;
  imaging_scans: Array<{
    id: string;
    modality: string;
    performed_at: string;
    dicom_study_uid: string;
    findings: string;
  }>;
}

const API_BASE = "http://localhost:8000";

export async function fetchDevices(): Promise<ConnectedDevice[]> {
  const res = await fetch(`${API_BASE}/api/pulmonary/devices`);
  if (!res.ok) throw new Error(`Failed to fetch devices (${res.status})`);
  return res.json();
}

export async function pollDevice(deviceId: string): Promise<ConnectedDevice> {
  const res = await fetch(`${API_BASE}/api/pulmonary/devices/${encodeURIComponent(deviceId)}/poll`, {
    method: "POST",
  });
  if (!res.ok) throw new Error(`Failed to poll device (${res.status})`);
  return res.json();
}

export async function fetchCompletePatient(patientId: string): Promise<UnifiedPatientRecord> {
  const res = await fetch(`${API_BASE}/api/pulmonary/patients/${encodeURIComponent(patientId)}/complete`);
  if (!res.ok) throw new Error(`Failed to fetch patient (${res.status})`);
  return res.json();
}
