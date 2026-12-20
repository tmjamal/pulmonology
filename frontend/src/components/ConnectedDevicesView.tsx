import React, { useMemo, useState } from "react";

export type ModalityCategory =
  | "pft"
  | "sleep_pap"
  | "ventilation_o2"
  | "imaging_bronch"
  | "cpet"
  | "lab_abg";

export type DeviceStatus = "online" | "degraded" | "offline" | "calibration_due";

export interface ConnectedDeviceItem {
  device_id: string;
  display_name: string;
  vendor: string;
  modality_category: ModalityCategory;
  integration_mode: string;
  endpoint_ref: string;
  location_code: string;
  capabilities: string[];
  status: DeviceStatus;
  queue_depth: number;
  last_seen_at?: string | null;
  last_sync_at?: string | null;
}

interface Props {
  devices: ConnectedDeviceItem[];
  onPollDevice?: (deviceId: string) => void;
}

export const ConnectedDevicesView: React.FC<Props> = ({ devices, onPollDevice }) => {
  const [categoryFilter, setCategoryFilter] = useState<string>("all");
  const [statusFilter, setStatusFilter] = useState<string>("all");
  const [search, setSearch] = useState<string>("");

  const filtered = useMemo(() => {
    return devices.filter((d) => {
      const matchesCat = categoryFilter === "all" || d.modality_category === categoryFilter;
      const matchesStatus = statusFilter === "all" || d.status === statusFilter;
      const q = search.trim().toLowerCase();
      const matchesQuery =
        !q ||
        d.display_name.toLowerCase().includes(q) ||
        d.vendor.toLowerCase().includes(q) ||
        d.location_code.toLowerCase().includes(q) ||
        d.capabilities.some((c) => c.toLowerCase().includes(q));
      return matchesCat && matchesStatus && matchesQuery;
    });
  }, [devices, categoryFilter, statusFilter, search]);

  const onlineCount = devices.filter((d) => d.status === "online").length;
  const totalQueue = devices.reduce((acc, d) => acc + (d.queue_depth || 0), 0);

  return (
    <section className="connected-devices-view">
      <header className="section-header">
        <h2>Connected Pulmonology Devices &amp; Data Sources</h2>
        <div className="summary-pills">
          <span>Total: {devices.length}</span>
          <span>Online: {onlineCount}</span>
          <span>Queued Items: {totalQueue}</span>
        </div>
      </header>

      <div className="filter-bar">
        <input
          type="text"
          placeholder="Search device, vendor, lab room, metric..."
          value={search}
          onChange={(e) => setSearch(e.target.value)}
        />
        <select value={categoryFilter} onChange={(e) => setCategoryFilter(e.target.value)}>
          <option value="all">All Modalities</option>
          <option value="pft">PFT / Spirometry / BodyBox / HypAir</option>
          <option value="sleep_pap">Sleep (PSG / PAP)</option>
          <option value="ventilation_o2">Ventilation &amp; O2</option>
          <option value="imaging_bronch">Imaging &amp; Bronchoscopy</option>
          <option value="cpet">CPET</option>
          <option value="lab_abg">Labs &amp; ABG</option>
        </select>
        <select value={statusFilter} onChange={(e) => setStatusFilter(e.target.value)}>
          <option value="all">All Statuses</option>
          <option value="online">Online</option>
          <option value="degraded">Degraded</option>
          <option value="offline">Offline</option>
          <option value="calibration_due">Calibration Due</option>
        </select>
      </div>

      <table className="devices-table">
        <thead>
          <tr>
            <th>Device</th>
            <th>Vendor</th>
            <th>Category</th>
            <th>Integration</th>
            <th>Location</th>
            <th>Capabilities</th>
            <th>Status</th>
            <th>Queue</th>
            <th>Last Sync</th>
            <th>Action</th>
          </tr>
        </thead>
        <tbody>
          {filtered.map((dev) => (
            <tr key={dev.device_id}>
              <td>
                <strong>{dev.display_name}</strong>
                <div className="muted">{dev.endpoint_ref}</div>
              </td>
              <td>{dev.vendor}</td>
              <td>{dev.modality_category}</td>
              <td>{dev.integration_mode}</td>
              <td>{dev.location_code}</td>
              <td>{dev.capabilities.join(", ")}</td>
              <td>{dev.status}</td>
              <td>{dev.queue_depth}</td>
              <td>{dev.last_sync_at ?? "—"}</td>
              <td>
                {onPollDevice && (
                  <button type="button" onClick={() => onPollDevice(dev.device_id)}>
                    Sync Now
                  </button>
                )}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </section>
  );
};
