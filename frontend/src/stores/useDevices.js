import { useEffect, useState } from "react";
import { api } from "../api/client";

export function observeVisible(refresh, interval = 2000) {
  let running = false;
  async function update() {
    if (running || document.visibilityState !== "visible") return;
    running = true;
    try {
      await refresh();
    } finally {
      running = false;
    }
  }
  update();
  const timer = interval ? setInterval(update, interval) : null;
  window.addEventListener("focus", update);
  document.addEventListener("visibilitychange", update);
  return () => {
    clearInterval(timer);
    window.removeEventListener("focus", update);
    document.removeEventListener("visibilitychange", update);
  };
}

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
    const stop = observeVisible(() => {
      if (socket.readyState !== WebSocket.OPEN) return load();
    }, 1500);
    return () => {
      active = false;
      stop();
      socket.close();
    };
  }, [house]);
  return devices;
}
