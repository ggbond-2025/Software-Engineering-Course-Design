import { useEffect, useState } from "react";
import { api } from "../api/client";

export function useDevices(house) {
  const [devices, setDevices] = useState([]);
  useEffect(() => {
    let active = true,
      socket;
    if (!house) return;
    const load = () =>
      api("devices", { house })
        .then((rows) => {
          if (active) setDevices(rows);
        })
        .catch(() => {
          if (active) setDevices([]);
        });
    load();
    socket = new WebSocket(
      (location.protocol === "https:" ? "wss://" : "ws://") +
        location.host +
        "/ws/state?house=" +
        encodeURIComponent(house),
    );
    socket.onmessage = (e) => {
      if (active) setDevices(JSON.parse(e.data));
    };
    socket.onclose = (e) => {
      if (active && e.code === 1008) setDevices([]);
    };
    const timer = setInterval(() => {
      if (socket.readyState !== WebSocket.OPEN) load();
    }, 1500);
    return () => {
      active = false;
      clearInterval(timer);
      socket.close();
    };
  }, [house]);
  return devices;
}
