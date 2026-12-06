"use client";

import { useCallback, useState } from "react";

/** Audio inputs (labels are only available after microphone permission) and the chosen one. */
export function useMicDevices() {
  const [devices, setDevices] = useState<MediaDeviceInfo[]>([]);
  const [deviceId, setDeviceId] = useState("");
  const refresh = useCallback(async () => {
    if (!navigator.mediaDevices?.enumerateDevices) return;
    const all = await navigator.mediaDevices.enumerateDevices().catch(() => []);
    setDevices(all.filter((d) => d.kind === "audioinput" && d.deviceId));
  }, []);
  return { devices, deviceId, setDeviceId, refresh };
}

export type MicDevices = ReturnType<typeof useMicDevices>;
