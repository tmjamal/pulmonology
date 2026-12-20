import React, { useState } from "react";
import { ConnectedDevicesView, ConnectedDeviceItem } from "./ConnectedDevicesView";

export interface DiagnosticEntry {
  id: string;
  type: string;
  performed_at: string;
  summary: string;
  ats_ers_grade?: string;
  reference_equation?: string;
  metrics?: Record<string, number>;
  loop_pdf_ref?: string;
}

export interface LabTestEntry {
  id: string;
  panel: string;
  collected_at: string;
  status: string;
  values: Record<string, number | string>;
}

export interface ImagingScanEntry {
  id: string;
  modality: string;
  performed_at: string;
  dicom_study_uid: string;
  findings: string;
}

export interface CompletePatientData {
  patient_id: string;
  demographics: {
    full_name: string;
    mrn: string;
    age: number;
    sex: string;
    pathway: string;
    home_therapy?: string;
  };
  connected_devices: ConnectedDeviceItem[];
  clinical_diagnostics: DiagnosticEntry[];
  lab_tests: LabTestEntry[];
  imaging_scans: ImagingScanEntry[];
}

type WorkspaceTab = "overview" | "diagnostics" | "labs" | "scans" | "devices";

interface Props {
  patient: CompletePatientData;
  onPollDevice?: (deviceId: string) => void;
}

export const PatientClinicalWorkspace: React.FC<Props> = ({ patient, onPollDevice }) => {
  const [activeTab, setActiveTab] = useState<WorkspaceTab>("overview");

  return (
    <div className="patient-clinical-workspace">
      <header className="patient-banner">
        <div>
          <h2>
            {patient.demographics.full_name} ({patient.demographics.mrn})
          </h2>
          <p>
            {patient.demographics.age}y / {patient.demographics.sex} &middot;{" "}
            {patient.demographics.pathway}
          </p>
          {patient.demographics.home_therapy && (
            <p className="therapy-note">Therapy: {patient.demographics.home_therapy}</p>
          )}
        </div>
      </header>

      <nav className="workspace-tabs" aria-label="Patient Clinical Sections">
        <button type="button" onClick={() => setActiveTab("overview")} aria-pressed={activeTab === "overview"}>
          Overview
        </button>
        <button type="button" onClick={() => setActiveTab("diagnostics")} aria-pressed={activeTab === "diagnostics"}>
          Diagnostics ({patient.clinical_diagnostics.length})
        </button>
        <button type="button" onClick={() => setActiveTab("labs")} aria-pressed={activeTab === "labs"}>
          Lab Tests ({patient.lab_tests.length})
        </button>
        <button type="button" onClick={() => setActiveTab("scans")} aria-pressed={activeTab === "scans"}>
          Scans &amp; Imaging ({patient.imaging_scans.length})
        </button>
        <button type="button" onClick={() => setActiveTab("devices")} aria-pressed={activeTab === "devices"}>
          Connected Devices ({patient.connected_devices.length})
        </button>
      </nav>

      <div className="workspace-body">
        {activeTab === "overview" && (
          <div className="overview-grid">
            <div className="panel">
              <h3>Latest Clinical Diagnostics</h3>
              {patient.clinical_diagnostics.map((d) => (
                <div key={d.id} className="entry-card">
                  <strong>{d.type}</strong> <span>({d.performed_at})</span>
                  <p>{d.summary}</p>
                </div>
              ))}
            </div>
            <div className="panel">
              <h3>Recent Lab Tests &amp; ABG</h3>
              {patient.lab_tests.map((l) => (
                <div key={l.id} className="entry-card">
                  <strong>{l.panel}</strong> <span>[{l.status}]</span>
                  <p>{Object.entries(l.values).map(([k, v]) => `${k}: ${v}`).join(" | ")}</p>
                </div>
              ))}
            </div>
            <div className="panel">
              <h3>Latest Scans &amp; Imaging</h3>
              {patient.imaging_scans.map((s) => (
                <div key={s.id} className="entry-card">
                  <strong>{s.modality}</strong> <span>({s.performed_at})</span>
                  <p>{s.findings}</p>
                </div>
              ))}
            </div>
          </div>
        )}

        {activeTab === "diagnostics" && (
          <div className="diagnostics-list">
            {patient.clinical_diagnostics.map((d) => (
              <article key={d.id} className="entry-card">
                <h3>{d.type}</h3>
                <p>
                  Performed: {d.performed_at}
                  {d.reference_equation ? ` · Ref: ${d.reference_equation}` : ""}
                  {d.ats_ers_grade ? ` · ATS/ERS Grade: ${d.ats_ers_grade}` : ""}
                </p>
                <p>{d.summary}</p>
                {d.metrics && (
                  <ul>
                    {Object.entries(d.metrics).map(([metric, val]) => (
                      <li key={metric}>
                        <strong>{metric}:</strong> {val}
                      </li>
                    ))}
                  </ul>
                )}
                {d.loop_pdf_ref && <p>Artifact: {d.loop_pdf_ref}</p>}
              </article>
            ))}
          </div>
        )}

        {activeTab === "labs" && (
          <div className="labs-list">
            {patient.lab_tests.map((l) => (
              <article key={l.id} className="entry-card">
                <h3>
                  {l.panel} ({l.status})
                </h3>
                <p>Collected: {l.collected_at}</p>
                <ul>
                  {Object.entries(l.values).map(([k, v]) => (
                    <li key={k}>
                      <strong>{k}:</strong> {String(v)}
                    </li>
                  ))}
                </ul>
              </article>
            ))}
          </div>
        )}

        {activeTab === "scans" && (
          <div className="scans-list">
            {patient.imaging_scans.map((s) => (
              <article key={s.id} className="entry-card">
                <h3>
                  {s.modality} ({s.performed_at})
                </h3>
                <p>DICOM Study UID: {s.dicom_study_uid}</p>
                <p>{s.findings}</p>
              </article>
            ))}
          </div>
        )}

        {activeTab === "devices" && (
          <ConnectedDevicesView devices={patient.connected_devices} onPollDevice={onPollDevice} />
        )}
      </div>
    </div>
  );
};
