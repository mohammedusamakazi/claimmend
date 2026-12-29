import { useEffect, useState } from "react";
import { NavLink, Navigate, Route, Routes } from "react-router-dom";
import { api, type Me } from "./api";
import Approvals from "./pages/Approvals";
import CaseDetail from "./pages/CaseDetail";
import Learned from "./pages/Learned";
import Login from "./pages/Login";
import Queue from "./pages/Queue";
import Reports from "./pages/Reports";
import Settings from "./pages/Settings";
import Skipped from "./pages/Skipped";

export default function App() {
  const [me, setMe] = useState<Me | null | undefined>(undefined);
  useEffect(() => { api.me().then(setMe).catch(() => setMe(null)); }, []);

  if (me === undefined) return <p className="muted pad">Loading…</p>;
  if (me === null) return <Login onSignedIn={setMe} />;

  return (
    <div className="shell">
      <header className="top">
        <span className="brand">ClaimMend</span>
        <nav>
          <NavLink to="/queue">Claims</NavLink>
          <NavLink to="/approvals">Approvals</NavLink>
          <NavLink to="/reports">Reports</NavLink>
          <NavLink to="/learned">Learned rules</NavLink>
          <NavLink to="/skipped">Skipped payers</NavLink>
          <NavLink to="/settings">Settings</NavLink>
        </nav>
        <span className="who">
          {me.username} ({me.role})
          <button className="link" onClick={() => api.logout().then(() => setMe(null))}>Sign out</button>
        </span>
      </header>
      <main>
        <Routes>
          <Route path="/" element={<Navigate to="/queue" replace />} />
          <Route path="/queue" element={<Queue />} />
          <Route path="/cases/:id" element={<CaseDetail me={me} />} />
          <Route path="/approvals" element={<Approvals me={me} />} />
          <Route path="/reports" element={<Reports />} />
          <Route path="/learned" element={<Learned me={me} />} />
          <Route path="/skipped" element={<Skipped />} />
          <Route path="/settings" element={<Settings me={me} />} />
        </Routes>
      </main>
    </div>
  );
}
