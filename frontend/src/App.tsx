import { Navigate, Route, Routes } from "react-router-dom";
import { AppShell } from "@/components/layout/AppShell";
import { Loading } from "@/components/ui";
import { useAuth } from "@/lib/auth";
import Audit from "@/pages/Audit";
import Dashboard from "@/pages/Dashboard";
import EmployeeProfile from "@/pages/EmployeeProfile";
import Employees from "@/pages/Employees";
import Leave from "@/pages/Leave";
import Login from "@/pages/Login";
import Meetings from "@/pages/Meetings";
import Outbox from "@/pages/Outbox";
import Policies from "@/pages/Policies";
import Reports from "@/pages/Reports";
import Tickets from "@/pages/Tickets";
import Workflows from "@/pages/Workflows";

function Protected() {
  const { user, loading } = useAuth();
  if (loading) return <div className="p-8"><Loading /></div>;
  if (!user) return <Navigate to="/login" replace />;
  return <AppShell />;
}

export default function App() {
  return (
    <Routes>
      <Route path="/login" element={<Login />} />
      <Route element={<Protected />}>
        <Route index element={<Dashboard />} />
        <Route path="employees" element={<Employees />} />
        <Route path="employees/:empId" element={<EmployeeProfile />} />
        <Route path="leave" element={<Leave />} />
        <Route path="meetings" element={<Meetings />} />
        <Route path="tickets" element={<Tickets />} />
        <Route path="workflows" element={<Workflows />} />
        <Route path="reports" element={<Reports />} />
        <Route path="audit" element={<Audit />} />
        <Route path="outbox" element={<Outbox />} />
        <Route path="policies" element={<Policies />} />
        <Route path="*" element={<Navigate to="/" replace />} />
      </Route>
    </Routes>
  );
}
