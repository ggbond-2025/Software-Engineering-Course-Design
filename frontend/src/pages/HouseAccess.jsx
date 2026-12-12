import React, { useEffect, useRef, useState } from "react";
import { api, requestId } from "../api/client";
import { Dialog, DuplicateRoomNotice, ErrorNotice, Field } from "../components/ui";

export function HouseAccess({ info, onSession, close }) {
  const [inbox, setInbox] = useState([]);
  const [team, setTeam] = useState({ members: [], invitations: [] });
  const [gateway, setGateway] = useState(null);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [renaming, setRenaming] = useState(false);
  const [roomName, setRoomName] = useState("");
  const [revision, refresh] = useState(0);
  const claimRequest = useRef(null);
  const house = info.houseId,
    manage = info.role === "admin";
  const base = "houses/" + encodeURIComponent(house);
  useEffect(() => {
    let active = true;
    async function load() {
      try {
        const [invitations, members, station] = await Promise.all([
          api("invitations"),
          manage ? api(base + "/members", { house }) : null,
          house ? api("house/gateway", { house }) : null,
        ]);
        if (active) {
          setInbox(invitations);
          if (members) setTeam(members);
          setGateway(station);
        }
      } catch (e) {
        if (active) setError(e.message);
      }
    }
    load();
    const timer = setInterval(load, 1800);
    return () => {
      active = false;
      clearInterval(timer);
    };
  }, [house, manage, revision]);
  async function act(task) {
    if (busy) return;
    setBusy(true);
    setError("");
    try {
      await task();
      refresh((n) => n + 1);
    } catch (e) {
      setError(e.message);
    } finally {
      setBusy(false);
    }
  }
  function form(event, task) {
    event.preventDefault();
    const f = event.currentTarget;
    const values = Object.fromEntries(new FormData(f));
    act(async () => {
      await task(values);
      f.reset();
    });
  }
  const send = (path, method, body) => api(path, { house, method, body });
  const label = info.houses.find((h) => h.houseId === house)?.name;
  function closeRename() {
    if (busy) return;
    setRenaming(false);
    setError("");
  }
  return (
    <main className="access-page service-shell">
      <nav className="service-nav" aria-label="家庭管理">
        <span className="service-link" aria-current="page">家庭账户</span>
        {house && <>
          <button onClick={() => close()}>进入房屋</button>
          <button onClick={() => close("equipment")}>设备与网关</button>
        </>}
      </nav>
      <header className="service-title">
        <h1>家庭账户</h1>
        <p>
          {info.username}{" "}
          {label && " · " + label + " · " + (manage ? "管理员" : "普通成员")}
        </p>
        <button
          onClick={() =>
            act(async () => {
              await api("logout", { method: "POST" });
              onSession(null);
            })
          }
        >
          退出登录
        </button>
      </header>
      {!renaming && <ErrorNotice error={error} />}
      <fieldset disabled={busy}>
        <section>
          <h2>接入新房屋</h2>
          <form
            onSubmit={(e) =>
              form(e, async (values) => {
                const signature = JSON.stringify(values);
                if (claimRequest.current?.signature !== signature)
                  claimRequest.current = { signature, id: requestId() };
                onSession(
                  await send("houses/claim", "POST", {
                    ...values,
                    requestId: claimRequest.current.id,
                  }),
                  true,
                );
                claimRequest.current = null;
              })
            }
          >
            <Field label="房屋名称">
              <input required name="name" />
            </Field>
            <Field label="现场配对码">
              <input required name="pairingCode" />
            </Field>
            <button className="primary">首绑并建屋</button>
          </form>
        </section>
        <section>
          <h2>我的房屋</h2>
          {!info.houses.length && <p>尚未加入房屋</p>}
          {info.houses.map((h) => (
            <button
              key={h.houseId}
              onClick={() =>
                act(async () =>
                  onSession(
                    await send("session/house", "PUT", { houseId: h.houseId }),
                  ),
                )
              }
            >
              {h.name}
            </button>
          ))}
          {house && (
            <p>
              {gateway?.binding
                ? gateway.count === null
                  ? "清单待同步"
                  : gateway.count + " 台电器"
                : "本屋尚未绑定网关"}
            </p>
          )}
          {manage && <button type="button" onClick={() => {
            setError("");
            setRenaming(true);
          }}>修改房屋名称</button>}
        </section>
        <section>
          <h2>收到的邀请</h2>
          {inbox.length ? (
            inbox.map((i) => (
              <p key={i.id}>
                {i.name}{" "}
                <button
                  onClick={() =>
                    act(async () =>
                      onSession(
                        await send("invitations/" + i.id + "/accept", "POST"),
                      ),
                    )
                  }
                >
                  接受邀请
                </button>
              </p>
            ))
          ) : (
            <p>暂无邀请</p>
          )}
        </section>
        {manage && (
          <section>
            <h2>本屋成员</h2>
            <form
              onSubmit={(e) =>
                form(e, (v) => send(base + "/invitations", "POST", v))
              }
            >
              <Field label="受邀账号">
                <input name="username" required />
              </Field>
              <button>发送邀请</button>
            </form>
            {team.invitations.map((i) => (
              <p key={i.id}>
                {i.target} · 待接受{" "}
                <button
                  onClick={() =>
                    act(() => send(base + "/invitations/" + i.id, "DELETE"))
                  }
                >
                  撤销邀请
                </button>
              </p>
            ))}
            {team.members.map((m) => (
              <p className="member" key={m.username}>
                {m.username} · {m.role === "admin" ? "管理员" : "普通成员"}{" "}
                <button
                  onClick={() =>
                    act(async () => {
                      await send(
                        base + "/members/" + encodeURIComponent(m.username),
                        "PATCH",
                        { role: m.role === "admin" ? "member" : "admin" },
                      );
                      onSession(await api("session"));
                    })
                  }
                >
                  {m.role === "admin" ? "降为成员" : "升为管理员"}
                </button>{" "}
                <button
                  onClick={() =>
                    act(async () => {
                      await send(
                        base + "/members/" + encodeURIComponent(m.username),
                        "DELETE",
                      );
                      onSession(await api("session"));
                    })
                  }
                >
                  移除成员
                </button>
              </p>
            ))}
          </section>
        )}
        {manage && (
          <section>
            <h2>户型房间</h2>
            {info.rooms.map((r) => (
              <span key={r.roomId}>{r.name} </span>
            ))}
            <form
              onReset={() => setRoomName("")}
              onSubmit={(e) =>
                form(e, async (v) => {
                  const { data, version } = await api(base + "/layout", { house, withVersion: true });
                  data.rooms.push({ roomId: v.roomId, name: v.name });
                  await api(base + "/layout", { house, method: "PUT", body: data, etag: version });
                  onSession(await api("session"));
                })
              }
            >
              <Field label="房间编号">
                <input required name="roomId" />
              </Field>
              <Field label="房间名称">
                <input required name="name" onChange={(event) => setRoomName(event.target.value)} />
              </Field>
              <button>添加房间</button>
            </form>
            <DuplicateRoomNotice name={roomName} rooms={info.rooms} />
          </section>
        )}
      </fieldset>
      {renaming && manage && (
        <Dialog title="修改房屋名称" close={closeRename}>
          <form className="editor" onSubmit={(event) => form(event, async (values) => {
            await send(base, "PATCH", values);
            onSession(await api("session"));
            setRenaming(false);
          })}>
            <Field label="房屋名称">
              <input name="name" defaultValue={label} data-dialog-focus required />
            </Field>
            <ErrorNotice error={error} />
            <footer>
              <button type="button" onClick={closeRename} disabled={busy}>取消</button>
              <button className="primary" disabled={busy}>保存名称</button>
            </footer>
          </form>
        </Dialog>
      )}
    </main>
  );
}
