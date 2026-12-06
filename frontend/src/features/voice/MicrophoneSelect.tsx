"use client";

import type { MicDevices } from "./useMicDevices";

export function MicrophoneSelect({ mic }: { mic: MicDevices }) {
  if (mic.devices.length < 2) return null;
  return (
    <label className="inline-field">
      <span>Microphone</span>
      <select value={mic.deviceId} onChange={(e) => mic.setDeviceId(e.target.value)}>
        <option value="">System default</option>
        {mic.devices.map((d, i) => (
          <option key={d.deviceId} value={d.deviceId}>
            {d.label || `Microphone ${i + 1}`}
          </option>
        ))}
      </select>
    </label>
  );
}
