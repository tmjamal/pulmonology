import React, { useEffect, useMemo, useState } from "react";
import { ConnectedDevice, fetchCompletePatient, fetchDevices, pollDevice, UnifiedPatientRecord } from "./api";

type Screen = "patient" | "devices";
type PatientTab = "overview" | "diagnostics" | "labs" | "scans" | "devices";

export const App: React.FC = () => {
  const [screen, setScreen] = useState<Screen>("patient");
  const [tab, setTab] = useState<PatientTab>("overview");
  const [patient, setPatient] = useState<UnifiedPatientRecord | null>(null);
  const [devices, setDevices] = useState<ConnectedDevice[]>([]);
  const [search, setSearch] = useState("");
  const [category, setCategory] = useState("all");
  const [error, setError] = useState<string | null>(null);

  const loadAll = async () => {
    try {
      setError(null);
      const [pt, devs] = await Promise.all([fetchCompletePatient("PT-2001"), fetchDevices()]);
      setPatient(pt);
      setDevices(devs);
    } catch (e) {
      setError(e instanceof Error ? e.message : "Failed to load pulmonology data");
    }
  };

  useEffect(() => {
    loadAll();
  }, []);

  const handlePoll = async (deviceId: string) => {
    await pollDevice(deviceId);
    await loadAll();
  };

  const filteredDevices = useMemo(() => {
    return devices.filter((d) => {
      const catOk = category === "all" || d.modality_category === category;
      const q = search.trim().toLowerCase();
      const qOk =
        !q ||
        d.display_name.toLowerCase().includes(q) ||
        d.vendor.toLowerCase().includes(q) ||
        d.location_code.toLowerCase().includes(q) ||
        d.capabilities.some((c) => c.toLowerCase().includes(q));
      return catOk && qOk;
    });
  }, [devices, category, search]);

  return (
    <div style={{ fontFamily: "system-ui, sans-serif", maxWidth: 1180, margin: "0 auto", padding: 20 }}>
      <header style={{ display: "flex", justifyContent: "space-between", alignItems: "center", marginBottom: 16 }}>
        <h1>PulmoCare — Pulmonology Department Software</h1>
        <div style={{ display: "flex", gap: 8 }}>
          <button type="button" onClick={() => setScreen("patient")}>Complete Patient Record</button>
          <button type="button" onClick={() => setScreen("devices")}>Connected Devices ({devices.length})</button>
        </div>
      </header>

      {error && <p style={{ color: "#b91c1c" }}>{error} — Start backend on http://localhost:8000</p>}

      {screen === "patient" && patient && (
        <section>
          <div style={{ padding: 14, border: "1px solid #cbd5e1", borderRadius: 8, marginBottom: 14 }}>
            <h2>{patient.demographics.full_name} ({patient.demographics.mrn})</h2>
            <p>{patient.demographics.age}y / {patient.demographics.sex} · {patient.demographics.pathway}</p>
            {patient.demographics.home_therapy && <p>Therapy: {patient.demographics.home_therapy}</p>}
          </div>

          <nav style={{ display: "flex", gap: 8, marginBottom: 14 }}>
            <button type="button" onClick={() => setTab("overview")}>Overview</button>
            <button type="button" onClick={() => setTab("diagnostics")}>Diagnostics ({patient.clinical_diagnostics.length})</button>
            <button type="button" onClick={() => setTab("labs")}>Lab Tests ({patient.lab_tests.length})</button>
            <button type="button" onClick={() => setTab("scans")}>Scans &amp; Imaging ({patient.imaging_scans.length})</button>
            <button type="button" onClick={() => setTab("devices")}>Connected Devices ({patient.connected_devices.length})</button>
          </nav>

          {tab === "overview" && (
            <div style={{ display: "grid", gridTemplateColumns: "repeat(3, 1fr)", gap: 12 }}>
              <div style={{ border: "1px solid #e2e8f0", padding: 12, borderRadius: 8 }}>
                <h3>Clinical Diagnostics</h3>
                {patient.clinical_diagnostics.map((d) => (
                  <div key={d.id} style={{ marginBottom: 10 }}>
                    <strong>{d.type}</strong>
                    <p>{d.summary}</p>
                  </div>
                ))}
              </div>
              <div style={{ border: "1px solid #e2e8f0", padding: 12, borderRadius: 8 }}>
                <h3>Lab Tests &amp; ABG</h3>
                {patient.lab_tests.map((l) => (
                  <div key={l.id} style={{ marginBottom: 10 }}>
                    <strong>{l.panel}</strong> ({l.status})
                    <p>{Object.entries(l.values).map(([k, v]) => `${k}: ${v}`).join(", ")}</p>
                  </div>
                ))}
              </div>
              <div style={{ border: "1px solid #e2e8f0", padding: 12, borderRadius: 8 }}>
                <h3>Scans &amp; Imaging</h3>
                {patient.imaging_scans.map((s) => (
                  <div key={s.id} style={{ marginBottom: 10 }}>
                    <strong>{s.modality}</strong> ({s.dicom_study_uid})
                    <p>{s.findings}</p>
                  </div>
                ))}
              </div>
            </div>
          )}

          {tab === "diagnostics" && patient.clinical_diagnostics.map((d) => (
            <div key={d.id} style={{ border: "1px solid #e2e8f0", padding: 12, borderRadius: 8, marginBottom: 10 }}>
              <h3>{d.type}</h3>
              <p>{d.summary}</p>
              {d.metrics && <p>Metrics: {Object.entries(d.metrics).map(([k, v]) => `${k}=${v}`).join(" | ")}</p>}
              {d.loop_pdf_ref && <p>Loop PDF: {d.loop_pdf_ref}</p>}
            </div>
          ))}

          {tab === "labs" && patient.lab_tests.map((l) => (
            <div key={l.id} style={{ border: "1px solid #e2e8f0", padding: 12, borderRadius: 8, marginBottom: 10 }}>
              <h3>{l.panel} — {l.status}</h3>
              <p>{Object.entries(l.values).map(([k, v]) => `${k}: ${v}`).join(" | ")}</p>
            </div>
          ))}

          {tab === "scans" && patient.imaging_scans.map((s) => (
            <div key={s.id} style={{ border: "1px solid #e2e8f0", padding: 12, borderRadius: 8, marginBottom: 10 }}>
              <h3>{s.modality} ({s.performed_at})</h3>
              <p>DICOM Study UID: {s.dicom_study_uid}</p>
              <p>{s.findings}</p>
            </div>
          ))}

          {tab === "devices" && (
            <DevicesTable devices={patient.connected_devices} onPoll={handlePoll} />
          )}
        </section>
      )}

      {screen === "devices" && (
        <section>
          <div style={{ display: "flex", gap: 8, marginBottom: 12 }}>
            <input
              placeholder="Search device, vendor, lab, metric..."
              value={search}
              onChange={(e) => setSearch(e.target.value)}
            />
            <select value={category} onChange={(e) => setCategory(e.target.value)}>
              <option value="all">All Modalities</option>
              <option value="pft">PFT (AscentConnect, SentrySuite, BodyBox, HypAir)</option>
              <option value="sleep_pap">Sleep &amp; PAP</option>
              <option value="ventilation_o2">Ventilation &amp; O2</option>
              <option value="imaging_bronch">Imaging &amp; Bronchoscopy</option>
              <option value="cpet">CPET</option>
              <option value="lab_abg">Labs &amp; ABG</option>
            </select>
          </div>
          <DevicesTable devices={filteredDevices} onPoll={handlePoll} />
        </section>
      )}
    </div>
  );
};

const DevicesTable: React.FC<{ devices: ConnectedDevice[]; onPoll: (id: string) => void }> = ({ devices, onPoll }) => (
  <table style={{ width: "100%", borderCollapse: "collapse" }}>
    <thead>
      <tr>
        <th style={{ textAlign: "left", borderBottom: "1px solid #cbd5e1", padding: 8 }}>Device</th>
        <th style={{ textAlign: "left", borderBottom: "1px solid #cbd5e1", padding: 8 }}>Vendor</th>
        <th style={{ textAlign: "left", borderBottom: "1px solid #cbd5e1", padding: 8 }}>Category</th>
        <th style={{ textAlign: "left", borderBottom: "1px solid #cbd5e1", padding: 8 }}>Mode</th>
        <th style={{ textAlign: "left", borderBottom: "1px solid #cbd5e1", padding: 8 }}>Location</th>
        <th style={{ textAlign: "left", borderBottom: "1px solid #cbd5e1", padding: 8 }}>Capabilities</th>
        <th style={{ textAlign: "left", borderBottom: "1px solid #cbd5e1", padding: 8 }}>Status</th>
        <th style={{ textAlign: "left", borderBottom: "1px solid #cbd5e1", padding: 8 }}>Sync</th>
      </tr>
    </thead>
    <tbody>
      {devices.map((d) => (
        <tr key={d.device_id}>
          <td style={{ borderBottom: "1px solid #e2e8f0", padding: 8 }}><strong>{d.display_name}</strong></td>
          <td style={{ borderBottom: "1px solid #e2e8f0", padding: 8 }}>{d.vendor}</td>
          <td style={{ borderBottom: "1px solid #e2e8f0", padding: 8 }}>{d.modality_category}</td>
          <td style={{ borderBottom: "1px solid #e2e8f0", padding: 8 }}>{d.integration_mode}</td>
          <td style={{ borderBottom: "1px solid #e2e8f0", padding: 8 }}>{d.location_code}</td>
          <td style={{ borderBottom: "1px solid #e2e8f0", padding: 8 }}>{d.capabilities.join(", ")}</td>
          <td style={{ borderBottom: "1px solid #e2e8f0", padding: 8 }}>{d.status}</td>
          <td style={{ borderBottom: "1px solid #e2e8f0", padding: 8 }}>
            <button type="button" onClick={() => onPoll(d.device_id)}>Poll Now</button>
          </td>
        </tr>
      ))}
    </tbody>
  </table>
);
