import { useMemo, useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import { DataTable, type Column } from "@/components/ui/DataTable";
import { Avatar, Badge, Button, Card, EmptyState, Input, PageHeader, QueryBoundary, Select, Tabs, statusTone } from "@/components/ui";
import { isHR, useAuth } from "@/lib/auth";
import { useEmployees } from "@/lib/queries";
import type { Employee } from "@/lib/types";
import { roleLabel } from "@/lib/utils";

function OrgNode({ emp, byManager }: { emp: Employee; byManager: Map<string, Employee[]> }) {
  const reports = byManager.get(emp.emp_id) ?? [];
  return (
    <li>
      <Link to={`/employees/${emp.emp_id}`} className="inline-flex items-center gap-2 rounded-lg border bg-card px-3 py-2 text-sm hover:bg-muted">
        <Avatar name={emp.name} className="h-7 w-7" />
        <span><span className="block font-medium leading-tight">{emp.name}</span><span className="block text-xs text-muted-foreground">{emp.title ?? roleLabel(emp.role)}</span></span>
      </Link>
      {reports.length > 0 && <ul className="ml-4 mt-2 space-y-2 border-l pl-4">{reports.map((r) => <OrgNode key={r.emp_id} emp={r} byManager={byManager} />)}</ul>}
    </li>
  );
}

export function OrgChart({ employees: all }: { employees: Employee[] }) {
  const employees = all.filter((e) => e.status !== "inactive"); // offboarded / rolled-back people are not in the org
  const ids = new Set(employees.map((e) => e.emp_id));
  const byManager = new Map<string, Employee[]>();
  for (const e of employees) if (e.manager_id && ids.has(e.manager_id)) byManager.set(e.manager_id, [...(byManager.get(e.manager_id) ?? []), e]);
  const roots = employees.filter((e) => !e.manager_id || !ids.has(e.manager_id));
  return <Card><ul className="space-y-2">{roots.map((r) => <OrgNode key={r.emp_id} emp={r} byManager={byManager} />)}</ul></Card>;
}

export default function Employees() {
  const query = useEmployees();
  const navigate = useNavigate();
  const { user } = useAuth();
  const [view, setView] = useState<"table" | "org">("table");
  const [search, setSearch] = useState("");
  const [dept, setDept] = useState("");
  const [showInactive, setShowInactive] = useState(false);

  const departments = useMemo(() => [...new Set((query.data ?? []).map((e) => e.department).filter(Boolean))] as string[], [query.data]);
  const filtered = useMemo(() => (query.data ?? []).filter((e) =>
    (showInactive || e.status !== "inactive") && (!dept || e.department === dept) && `${e.name} ${e.emp_id} ${e.title ?? ""} ${e.email ?? ""}`.toLowerCase().includes(search.toLowerCase())), [query.data, search, dept, showInactive]);

  const columns: Column<Employee>[] = [
    { key: "name", header: "Name", sortValue: (e) => e.name, render: (e) => <span className="flex items-center gap-2"><Avatar name={e.name} className="h-7 w-7" /><span className="font-medium">{e.name}</span></span> },
    { key: "emp_id", header: "ID", sortValue: (e) => e.emp_id },
    { key: "title", header: "Title", sortValue: (e) => e.title ?? "" },
    { key: "department", header: "Department", sortValue: (e) => e.department ?? "", render: (e) => e.department ?? "–" },
    { key: "location", header: "Location", sortValue: (e) => e.location ?? "", render: (e) => e.location ?? "–" },
    { key: "role", header: "Role", sortValue: (e) => e.role, render: (e) => roleLabel(e.role) },
    { key: "status", header: "Status", sortValue: (e) => e.status, render: (e) => <Badge tone={statusTone(e.status)}>{e.status}</Badge> },
  ];

  return (
    <>
      <PageHeader title="Employees" description="Company directory." actions={isHR(user) && <Button onClick={() => navigate("/workflows?new=1")}>Onboard new employee</Button>} />
      <div className="mb-4 flex flex-wrap items-center justify-between gap-3">
        <Tabs tabs={[{ id: "table", label: "Directory" }, { id: "org", label: "Org chart" }]} value={view} onChange={setView} />
        {view === "table" && (
          <div className="flex gap-2">
            <Input placeholder="Search name, ID, title…" aria-label="Search employees" value={search} onChange={(e) => setSearch(e.target.value)} className="w-64" />
            <label className="flex items-center gap-1 text-sm text-muted-foreground"><input type="checkbox" checked={showInactive} onChange={(e) => setShowInactive(e.target.checked)} />Show inactive</label>
            <Select aria-label="Filter by department" value={dept} onChange={(e) => setDept(e.target.value)} className="w-44"><option value="">All departments</option>{departments.map((d) => <option key={d}>{d}</option>)}</Select>
          </div>
        )}
      </div>
      <QueryBoundary query={query} isEmpty={(d) => d.length === 0} empty={<EmptyState title="No employees yet" hint="Run the seed command or start an onboarding." />}>
        {(data) => view === "org" ? <OrgChart employees={data} /> :
          filtered.length === 0 ? <EmptyState title="No matches" hint="Try a different search." /> :
            <DataTable rows={filtered} columns={columns} rowKey={(e) => e.emp_id} onRowClick={(e) => navigate(`/employees/${e.emp_id}`)} />}
      </QueryBoundary>
    </>
  );
}
