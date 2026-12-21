import { useQuery } from "@tanstack/react-query";
import { Card, CardTitle, PageHeader, QueryBoundary } from "@/components/ui";
import { DataTable } from "@/components/ui/DataTable";
import { api } from "@/lib/api";
import type { Headcount, LeaveUtilisation, TicketSla } from "@/lib/types";

export default function Reports() {
  const headcount = useQuery({ queryKey: ["r-headcount"], queryFn: () => api<Headcount>("/api/reports/headcount") });
  const leave = useQuery({ queryKey: ["r-leave"], queryFn: () => api<LeaveUtilisation>("/api/reports/leave-utilisation") });
  const sla = useQuery({ queryKey: ["r-sla"], queryFn: () => api<TicketSla>("/api/reports/ticket-sla") });
  return (
    <>
      <PageHeader title="Reports" description="HR sees the whole company; managers see their team." />
      <div className="space-y-4">
        <Card>
          <CardTitle>Headcount by department</CardTitle>
          <QueryBoundary query={headcount}>{(d) => <DataTable rows={d.departments} rowKey={(r) => r.department} columns={[{ key: "department", header: "Department", sortValue: (r) => r.department }, { key: "headcount", header: "Headcount", sortValue: (r) => r.headcount }]} />}</QueryBoundary>
        </Card>
        <Card>
          <CardTitle>Leave utilisation</CardTitle>
          <QueryBoundary query={leave}>{(d) => <DataTable rows={d.by_type} rowKey={(r) => r.leave_type} columns={[{ key: "leave_type", header: "Type", sortValue: (r) => r.leave_type }, { key: "used_days", header: "Used", sortValue: (r) => r.used_days }, { key: "entitled_days", header: "Entitled", sortValue: (r) => r.entitled_days }, { key: "utilisation_pct", header: "Utilisation", sortValue: (r) => r.utilisation_pct, render: (r) => `${r.utilisation_pct}%` }]} />}</QueryBoundary>
        </Card>
        <Card>
          <CardTitle>Ticket SLA by priority</CardTitle>
          <QueryBoundary query={sla}>{(d) => <><p className="mb-3 text-sm">Compliance: <strong>{d.summary.sla_compliance_pct}%</strong> · {d.summary.open} open · {d.summary.breached_open} overdue</p><DataTable rows={d.by_priority} rowKey={(r) => r.priority} columns={[{ key: "priority", header: "Priority", sortValue: (r) => r.priority }, { key: "total", header: "Total", sortValue: (r) => r.total }, { key: "met", header: "Met", sortValue: (r) => r.met }, { key: "missed", header: "Missed", sortValue: (r) => r.missed }, { key: "breached_open", header: "Overdue (open)", sortValue: (r) => r.breached_open }]} /></>}</QueryBoundary>
        </Card>
      </div>
    </>
  );
}
