import { useQuery } from "@tanstack/react-query";
import { ArrowLeft } from "lucide-react";
import { Link, useParams } from "react-router-dom";
import { Avatar, Badge, Card, CardTitle, PageHeader, QueryBoundary, statusTone } from "@/components/ui";
import { api } from "@/lib/api";
import { nameOf, useEmployees } from "@/lib/queries";
import type { Balance, Employee } from "@/lib/types";
import { formatDate, roleLabel } from "@/lib/utils";

export default function EmployeeProfile() {
  const { empId = "" } = useParams();
  const all = useEmployees();
  const query = useQuery({ queryKey: ["employee", empId], queryFn: () => api<Employee>(`/api/employees/${empId}`) });
  const balance = useQuery({ queryKey: ["balance", empId], queryFn: () => api<Balance>(`/api/leave/balance/${empId}`), retry: false });

  return (
    <>
      <Link to="/employees" className="mb-4 inline-flex items-center gap-1 text-sm text-muted-foreground hover:text-foreground"><ArrowLeft className="h-4 w-4" />Back to employees</Link>
      <QueryBoundary query={query}>
        {(e) => (
          <>
            <PageHeader title={e.name} description={`${e.title ?? roleLabel(e.role)} · ${e.department ?? "No department"}`} actions={<Avatar name={e.name} className="h-14 w-14 text-lg" />} />
            <div className="grid gap-4 lg:grid-cols-2">
              <Card>
                <CardTitle>Profile</CardTitle>
                <dl className="grid grid-cols-[8rem_1fr] gap-y-2 text-sm">
                  <dt className="text-muted-foreground">Employee ID</dt><dd>{e.emp_id}</dd>
                  <dt className="text-muted-foreground">Email</dt><dd>{e.email ?? "–"}</dd>
                  <dt className="text-muted-foreground">Role</dt><dd>{roleLabel(e.role)}</dd>
                  <dt className="text-muted-foreground">Manager</dt><dd>{nameOf(all.data, e.manager_id)}</dd>
                  <dt className="text-muted-foreground">Location</dt><dd>{e.location ?? "–"} ({e.timezone})</dd>
                  <dt className="text-muted-foreground">Hired</dt><dd>{formatDate(e.hired_date)}</dd>
                  <dt className="text-muted-foreground">Status</dt><dd><Badge tone={statusTone(e.status)}>{e.status}</Badge></dd>
                </dl>
              </Card>
              <Card>
                <CardTitle>Leave balance</CardTitle>
                {balance.isError ? <p className="text-sm text-muted-foreground">You can only see balances of yourself, your reports (managers) or everyone (HR).</p> :
                  <QueryBoundary query={balance}>{(b) => <ul className="space-y-2">{Object.entries(b.balances).map(([k, v]) => <li key={k} className="flex justify-between text-sm"><span className="capitalize">{k}</span><span className="font-semibold">{v} days</span></li>)}</ul>}</QueryBoundary>}
              </Card>
            </div>
          </>
        )}
      </QueryBoundary>
    </>
  );
}
