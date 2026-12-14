import React, { useEffect, useState } from "react";
import { createRoot } from "react-dom/client";
import { api } from "./api/client";
import { HouseAccess } from "./pages/HouseAccess";
import { Login } from "./pages/Login";
import { Workspace } from "./pages/Workspace";
import "../../演示demo/surface.css";
import "../../演示demo/services.css";
import "./style.css";

function App() {
  const [info, setInfo] = useState(undefined);
  const [error, setError] = useState("");
  useEffect(() => {
    if (!info) return;
    let active = true;
    const refresh = () =>
      api("session")
        .then((current) => {
          if (active)
            setInfo((previous) =>
              JSON.stringify(previous) === JSON.stringify(current)
                ? previous
                : current,
            );
        })
        .catch(() => {});
    const timer = setInterval(refresh, 1200);
    window.addEventListener("focus", refresh);
    return () => {
      active = false;
      clearInterval(timer);
      window.removeEventListener("focus", refresh);
    };
  }, [info?.username]);
  useEffect(() => {
    const ended = () => setInfo(null);
    window.addEventListener("session-ended", ended);
    api("session")
      .then(setInfo)
      .catch((e) => {
        if (e.status !== 401) setError(e.message);
      });
    return () => window.removeEventListener("session-ended", ended);
  }, []);
  if (info === undefined)
    return (
      <main className="empty">
        {error || "正在连接本地服务"}
        {error && <button onClick={() => location.reload()}>重试</button>}
      </main>
    );
  if (info && !info.houseId) return <HouseAccess info={info} onSession={setInfo} />;
  return info ? (
    <Workspace
      key={info.username + "/" + info.houseId + "/" + info.role}
      info={info}
      onSession={setInfo}
    />
  ) : (
    <Login onLogin={setInfo} />
  );
}

createRoot(document.getElementById("root")).render(<App />);
