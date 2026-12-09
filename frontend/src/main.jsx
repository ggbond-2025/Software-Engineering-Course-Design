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
  const [access, setAccess] = useState(false);
  const [landingPage, setLandingPage] = useState("layout");
  function applySession(next) {
    if (!next || next.houseId !== info?.houseId) setLandingPage("layout");
    setInfo(next);
  }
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
    const ended = () => applySession(null);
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
  if (info && (access || !info.houseId))
    return (
      <HouseAccess
        key={info.username + "/" + info.houseId}
        info={info}
        onSession={(next, claimed) => {
          if (claimed) setAccess(true);
          applySession(next);
        }}
        close={(page = "layout") => {
          setLandingPage(page);
          setAccess(false);
        }}
      />
    );
  return info ? (
    <Workspace
      key={info.username + "/" + info.houseId + "/" + info.role}
      info={info}
      landingPage={landingPage}
      onSession={applySession}
      openAccount={() => setAccess(true)}
    />
  ) : (
    <Login onLogin={setInfo} />
  );
}

createRoot(document.getElementById("root")).render(<App />);
