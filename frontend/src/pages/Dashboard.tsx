import { useQuery } from "@tanstack/react-query";
import { Bar, BarChart, CartesianGrid, Cell, Legend, Pie, PieChart, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { Badge, Card, CardTitle, ErrorState, Loading, PageHeader, QueryBoundary, statusTone } from "@/components/ui";
import { api } from "@/lib/api";
import { isManagerOrHR, useAuth } from "@/lib/auth";
import type { Balance, Headcount, LeaveRequest, LeaveUtilisation, Meeting, Ticket, TicketSla } from "@/lib/types";
import { formatDateTime } from "@/lib/utils";

const COLORS = ["#6366f1", "#10b981", "#f59e0b", "#ef4444", "#06b6d4", "#8b5cf6"];

function Kpi({ label, value, hint }: { label: string; value: string | number; hint?: string }) {
  return (
    <Card>
      <p className="text-sm text-muted-foreground">{label}</p>
      <p className="mt-1 text-3xl font-semibold">{value}</p>
      {hint && <p className="mt-1 text-xs text-muted-foreground">{hint}</p>}
    </Card>
  );
}

function ChartCard({ title, children }: { title: string; children: React.ReactNode }) {
  return <Card><CardTitle>{title}</CardTitle><div className="h-64">{children}</div></Card>;
}

function ManagerView() {
  const headcount = useQuery({ queryKey: ["r-headcount"], queryFn: () => api<Headcount>("/api/reports/headcount") });
  const leave = useQuery({ queryKey: ["r-leave"], queryFn: () => api<LeaveUtilisation>("/api/reports/leave-utilisation") });
  const sla = useQuery({ queryKey: ["r-sla"], queryFn: () => api<TicketSla>("/api/reports/ticket-sla") });
  const pending = useQuery({ queryKey: ["pending"], queryFn: () => api<LeaveRequest[]>("/api/leave/requests/pending") });

  if (headcount.isError || leave.isError || sla.isError) return <ErrorState error={headcount.error ?? leave.error ?? sla.error} />;
  if (!headcount.data || !leave.data || !sla.data) return <Loading />;
  const s = sla.data.summary;
  return (
    <>
      <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
        <Kpi label="Headcount" value={headcount.data.total} hint={`${headcount.data.departments.length} departments`} />
        <Kpi label="Pending approvals" value={pending.data?.length ?? "…"} hint="Leave requests waiting" />
        <Kpi label="Open tickets" value={s.open} hint={`${s.breached_open} past SLA`} />
        <Kpi label="SLA compliance" value={`${s.sla_compliance_pct}%`} hint={s.avg_resolution_hours ? `Avg ${s.avg_resolution_hours}h to resolve` : undefined} />
      </div>
      <div className="mt-4 grid gap-4 lg:grid-cols-2">
        <ChartCard title="Headcount by department">
          <ResponsiveContainer><BarChart data={headcount.data.departments}><CartesianGrid strokeDasharray="3 3" opacity={0.3} /><XAxis dataKey="department" fontSize={12} /><YAxis allowDecimals={false} fontSize={12} /><Tooltip /><Bar dataKey="headcount" fill="#6366f1" radius={[4, 4, 0, 0]} /></BarChart></ResponsiveContainer>
        </ChartCard>
        <ChartCard title={`Leave days used by type (${leave.data.year})`}>
          <ResponsiveContainer><BarChart data={leave.data.by_type}><CartesianGrid strokeDasharray="3 3" opacity={0.3} /><XAxis dataKey="leave_type" fontSize={12} /><YAxis fontSize={12} /><Tooltip /><Legend /><Bar dataKey="used_days" name="Used" fill="#10b981" radius={[4, 4, 0, 0]} /><Bar dataKey="entitled_days" name="Entitled" fill="#94a3b8" radius={[4, 4, 0, 0]} /></BarChart></ResponsiveContainer>
        </ChartCard>
        <ChartCard title="Tickets by priority and SLA">
          <ResponsiveContainer><BarChart data={sla.data.by_priority}><CartesianGrid strokeDasharray="3 3" opacity={0.3} /><XAxis dataKey="priority" fontSize={12} /><YAxis allowDecimals={false} fontSize={12} /><Tooltip /><Legend /><Bar dataKey="met" name="Met" stackId="a" fill="#10b981" /><Bar dataKey="missed" name="Missed" stackId="a" fill="#f59e0b" /><Bar dataKey="breached_open" name="Breached (open)" stackId="a" fill="#ef4444" /></BarChart></ResponsiveContainer>
        </ChartCard>
        <ChartCard title="Leave days by department">
          {leave.data.by_department.length === 0 ? <p className="py-20 text-center text-sm text-muted-foreground">No approved leave yet this year.</p> :
            <ResponsiveContainer><PieChart><Pie data={leave.data.by_department} dataKey="used_days" nameKey="department" outerRadius={90} label>{leave.data.by_department.map((_, i) => <Cell key={i} fill={COLORS[i % COLORS.length]} />)}</Pie><Tooltip /><Legend /></PieChart></ResponsiveContainer>}
        </ChartCard>
      </div>
    </>
  );
}

function PersonalView({ empId }: { empId: string }) {
  const balance = useQuery({ queryKey: ["balance"], queryFn: () => api<Balance>("/api/leave/balance") });
  const tickets = useQuery({ queryKey: ["tickets"], queryFn: () => api<Ticket[]>("/api/tickets") });
  const meetings = useQuery({ queryKey: ["meetings", empId], queryFn: () => api<Meeting[]>("/api/meetings") });
  const upcoming = (meetings.data ?? []).filter((m) => new Date(m.date) >= new Date()).sort((a, b) => a.date.localeCompare(b.date)).slice(0, 5);
  return (
    <div className="mt-4 grid gap-4 lg:grid-cols-3">
      <Card>
        <CardTitle>My leave balance</CardTitle>
        <QueryBoundary query={balance}>
          {(b) => <ul className="space-y-2">{Object.entries(b.balances).map(([k, v]) => <li key={k} className="flex justify-between text-sm"><span className="capitalize">{k}</span><span className="font-semibold">{v} days</span></li>)}</ul>}
        </QueryBoundary>
      </Card>
      <Card>
        <CardTitle>My tickets</CardTitle>
        <QueryBoundary query={tickets} isEmpty={(t) => t.length === 0} empty={<p className="text-sm text-muted-foreground">No tickets.</p>}>
          {(t) => <ul className="space-y-2">{t.slice(0, 5).map((x) => <li key={x.ticket_id} className="flex items-center justify-between gap-2 text-sm"><span className="truncate">{x.item}</span><Badge tone={statusTone(x.status)}>{x.status}</Badge></li>)}</ul>}
        </QueryBoundary>
      </Card>
      <Card>
        <CardTitle>Upcoming meetings</CardTitle>
        {meetings.isLoading ? <Loading rows={2} /> : upcoming.length === 0 ? <p className="text-sm text-muted-foreground">Nothing scheduled.</p> :
          <ul className="space-y-2">{upcoming.map((m) => <li key={m.meeting_id} className="text-sm"><span className="font-medium">{m.topic}</span><br /><span className="text-xs text-muted-foreground">{formatDateTime(m.date)} · {m.duration_minutes} min</span></li>)}</ul>}
      </Card>
    </div>
  );
}

export default function Dashboard() {
  const { user } = useAuth();
  return (
    <>
      <PageHeader title={`Welcome, ${user?.name.split(" ")[0] ?? ""}`} description="Here is what is happening across the company." />
      {isManagerOrHR(user) && <ManagerView />}
      {user && <PersonalView empId={user.emp_id} />}
    </>
  );
}
