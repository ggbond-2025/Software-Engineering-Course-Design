import React, { useState } from "react";
import { ArrowRight } from "lucide-react";
import { api } from "../api/client";
import { Brand, ErrorNotice, Field } from "../components/ui";

const sampleAccounts = {
  admin: ["管理员", "HomeAdmin123"],
  member: ["普通成员", "HomeMember123"],
  other: ["另一屋管理员", "OtherAdmin123"],
};

export function Login({ onLogin }) {
  const [user, setUser] = useState("");
  const [pass, setPass] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  async function enter(e) {
    e.preventDefault();
    setBusy(true);
    try {
      onLogin(
        await api(
          e.nativeEvent.submitter?.value === "register" ? "register" : "login",
          { method: "POST", body: { username: user, password: pass } },
        ),
      );
    } catch (err) {
      setError(err.message);
    } finally {
      setBusy(false);
    }
  }
  return (
    <main className="login">
      <div className="login-sheet">
        <aside className="cover">
          <Brand />
          <div className="cover-title">
            <h1>家庭物品台账</h1>
            <p>家具与智能电器的登记、分类与维护</p>
          </div>
          <img
            className="cover-model"
            src="/models/living-room.webp"
            alt="用家具库中的沙发、茶几和落地灯组成的客厅示意图"
          />
        </aside>
        <form onSubmit={enter} className="login-form">
          <h2>登录住宅</h2>
          <Field label="账号">
            <input
              autoComplete="username"
              autoFocus
              value={user}
              onChange={(e) => setUser(e.target.value)}
            />
          </Field>
          <Field label="密码">
            <input
              type="password"
              autoComplete="current-password"
              value={pass}
              onChange={(e) => setPass(e.target.value)}
            />
          </Field>
          <ErrorNotice error={error} />
          <button className="primary" disabled={busy}>
            登录
            <ArrowRight size={16} />
          </button>
          <button value="register" disabled={busy}>
            注册账号
          </button>
          <div className="samples">
            <small>填入本地测试账号</small>
            <div>
              {Object.entries(sampleAccounts).map(([id, [label, pwd]]) => (
                <button
                  key={id}
                  type="button"
                  onClick={() => {
                    setUser(id);
                    setPass(pwd);
                    setError("");
                  }}
                >
                  {label}
                </button>
              ))}
            </div>
          </div>
        </form>
      </div>
    </main>
  );
}
