import { zodResolver } from "@hookform/resolvers/zod";
import { useMutation, useQueries, useQuery, useQueryClient } from "@tanstack/react-query";
import { ChevronLeft, ChevronRight } from "lucide-react";
import { useMemo, useState } from "react";
import { useForm } from "react-hook-form";
import { toast } from "sonner";
import { z } from "zod";
import { Badge, Button, Card, CardTitle, EmptyState, Field, Input, Modal, PageHeader, QueryBoundary, Select, Tabs, Textarea, statusTone } from "@/components/ui";
import { DataTable, type Column } from "@/components/ui/DataTable";
import { api } from "@/lib/api";
import { isHR, isManager, isManagerOrHR, useAuth } from "@/lib/auth";
import { nameOf, useEmployees } from "@/lib/queries";
import type { Balance, LeaveRequest } from "@/lib/types";
import { cn, formatDate, isoDate } from "@/lib/utils";

export const leaveSchema = z.object({
  leave_type: z.enum(["casual", "sick", "earned"]),
  start_date: z.string().min(1, "Choose a start date"),
  end_date: z.string().min(1, "Choose an end date"),
  half_day: z.enum(["", "first_half", "second_half"]),
  reason: z.string().max(500, "Keep the reason under 500 characters"),
}).refine((v) => !v.start_date || !v.end_date || v.end_date >= v.start_date, { path: ["end_date"], message: "End date cannot be before the start date" })
  .refine((v) => !v.half_day || v.start_date === v.end_date, { path: ["half_day"], message: "A half day needs the same start and end date" });
type LeaveForm = z.infer<typeof leaveSchema>;

const POLICY_HINTS: Record<string, string> = {
  casual: "Casual leave: planned time off. Weekends and company holidays are not counted.",
  sick: "Sick leave: for illness. Tell your manager as early as you can.",
  earned: "Earned leave: accrues monthly and can be carried forward up to a cap.",
};

function ApplyForm({ onDone }: { onDone: () => void }) {
  const qc = useQueryClient();
  const balance = useQuery({ queryKey: ["balance"], queryFn: () => api<Balance>("/api/leave/balance") });
  const form = useForm<LeaveForm>({ resolver: zodResolver(leaveSchema), defaultValues: { leave_type: "casual", start_date: "", end_date: "", half_day: "", reason: "" } });
  const type = form.watch("leave_type");
  const errors = form.formState.errors;

  const submit = useMutation({
    mutationFn: (v: LeaveForm) => api<{ message?: string; warnings?: string[] }>("/api/leave/requests", { method: "POST", idempotent: true, body: { ...v, half_day: v.half_day || null } }),
    onSuccess: (res) => {
      toast.success(res.message ?? "Leave request submitted.");
      res.warnings?.forEach((w) => toast.warning(w));
      form.reset();
      void qc.invalidateQueries({ queryKey: ["leave-requests"] });
      void qc.invalidateQueries({ queryKey: ["balance"] });
      onDone();
    },
    onError: (e: Error) => toast.error(e.message),
  });

  return (
    <div className="grid gap-4 lg:grid-cols-3">
      <Card className="lg:col-span-2">
        <form className="space-y-4" noValidate onSubmit={form.handleSubmit((v) => submit.mutate(v))}>
          <div className="grid gap-4 sm:grid-cols-2">
            <Field label="Leave type" hint={POLICY_HINTS[type]}>
              <Select {...form.register("leave_type")}><option value="casual">Casual</option><option value="sick">Sick</option><option value="earned">Earned</option></Select>
            </Field>
            <Field label="Half day" error={errors.half_day?.message}>
              <Select {...form.register("half_day")}><option value="">Full day(s)</option><option value="first_half">First half</option><option value="second_half">Second half</option></Select>
            </Field>
            <Field label="Start date" error={errors.start_date?.message}><Input type="date" {...form.register("start_date")} /></Field>
            <Field label="End date" error={errors.end_date?.message}><Input type="date" {...form.register("end_date")} /></Field>
          </div>
          <Field label="Reason (optional)" error={errors.reason?.message}><Textarea {...form.register("reason")} /></Field>
          <Button type="submit" loading={submit.isPending}>Submit request</Button>
        </form>
      </Card>
      <Card>
        <CardTitle>Your balance</CardTitle>
        <QueryBoundary query={balance}>
          {(b) => <ul className="space-y-2">{Object.entries(b.balances).map(([k, v]) => <li key={k} className={cn("flex justify-between rounded-md px-2 py-1 text-sm capitalize", k === type && "bg-primary/10")}><span>{k}</span><span className="font-semibold">{v} days</span></li>)}</ul>}
        </QueryBoundary>
        <p className="mt-4 text-xs text-muted-foreground">Requests within your balance are approved automatically. A request above your balance goes to your manager (or HR) and stays “pending” until a person decides. Nobody can approve their own request, so if you are HR or a manager, another approver decides yours.</p>
      </Card>
    </div>
  );
}

function MyRequests() {
  const { user } = useAuth();
  const qc = useQueryClient();
  const query = useQuery({ queryKey: ["leave-requests", user?.emp_id], queryFn: () => api<LeaveRequest[]>("/api/leave/requests") });
  const cancel = useMutation({
    mutationFn: (id: number) => api(`/api/leave/requests/${id}/cancel`, { method: "POST" }),
    onSuccess: () => { toast.success("Request cancelled. Balance restored."); void qc.invalidateQueries({ queryKey: ["leave-requests"] }); void qc.invalidateQueries({ queryKey: ["balance"] }); },
    onError: (e: Error) => toast.error(e.message),
  });
  const columns: Column<LeaveRequest>[] = [
    { key: "request_id", header: "#", sortValue: (r) => r.request_id },
    { key: "leave_type", header: "Type", sortValue: (r) => r.leave_type, render: (r) => <span className="capitalize">{r.leave_type}</span> },
    { key: "start_date", header: "Dates", sortValue: (r) => r.start_date, render: (r) => `${formatDate(r.start_date)} – ${formatDate(r.end_date)}${r.half_day ? ` (${r.half_day.replace("_", " ")})` : ""}` },
    { key: "days_requested", header: "Days", sortValue: (r) => r.days_requested },
    { key: "status", header: "Status", sortValue: (r) => r.status, render: (r) => <Badge tone={statusTone(r.status)}>{r.status}</Badge> },
    { key: "actions", header: "", render: (r) => ["pending", "approved"].includes(r.status) ? <Button size="sm" variant="outline" loading={cancel.isPending && cancel.variables === r.request_id} onClick={() => cancel.mutate(r.request_id)}>Cancel</Button> : null },
  ];
  return (
    <QueryBoundary query={query} isEmpty={(d) => d.length === 0} empty={<EmptyState title="No leave requests yet" hint="Use the Apply tab to request time off." />}>
      {(rows) => <DataTable rows={rows} columns={columns} rowKey={(r) => r.request_id} />}
    </QueryBoundary>
  );
}

function Approvals() {
  const qc = useQueryClient();
  const employees = useEmployees();
  const query = useQuery({ queryKey: ["pending"], queryFn: () => api<LeaveRequest[]>("/api/leave/requests/pending") });
  const [confirm, setConfirm] = useState<{ req: LeaveRequest; decision: "approved" | "rejected" } | null>(null);
  const decide = useMutation({
    mutationFn: (v: { id: number; decision: string }) => api(`/api/leave/requests/${v.id}/decision`, { method: "POST", body: { decision: v.decision } }),
    onSuccess: (_d, v) => { toast.success(`Request ${v.decision}.`); setConfirm(null); void qc.invalidateQueries({ queryKey: ["pending"] }); },
    onError: (e: Error) => { toast.error(e.message); setConfirm(null); },
  });
  return (
    <>
      <QueryBoundary query={query} isEmpty={(d) => d.length === 0} empty={<EmptyState title="Nothing waiting" hint="New requests from your team will show up here." />}>
        {(rows) => (
          <div className="space-y-3">
            {rows.map((r) => (
              <Card key={r.request_id} className="flex flex-wrap items-center justify-between gap-3">
                <div>
                  <p className="font-medium">{nameOf(employees.data, r.emp_id)} <span className="font-normal text-muted-foreground">· {r.leave_type} · {r.days_requested} day(s)</span></p>
                  <p className="text-sm text-muted-foreground">{formatDate(r.start_date)} – {formatDate(r.end_date)}{r.reason ? ` · “${r.reason}”` : ""}</p>
                  <div className="mt-1 flex flex-wrap gap-1">
                    {r.escalated && <Badge tone="danger">Escalated</Badge>}
                    {r.coverage_warnings?.map((w) => <Badge key={w} tone="warning">{w}</Badge>)}
                  </div>
                </div>
                <div className="flex gap-2">
                  <Button variant="success" size="sm" onClick={() => setConfirm({ req: r, decision: "approved" })}>Approve</Button>
                  <Button variant="danger" size="sm" onClick={() => setConfirm({ req: r, decision: "rejected" })}>Reject</Button>
                </div>
              </Card>
            ))}
          </div>
        )}
      </QueryBoundary>
      <Modal open={confirm !== null} title={`${confirm?.decision === "approved" ? "Approve" : "Reject"} this request?`} onClose={() => setConfirm(null)}>
        {confirm && (
          <div className="space-y-4">
            <p className="text-sm">{nameOf(employees.data, confirm.req.emp_id)} · {formatDate(confirm.req.start_date)} – {formatDate(confirm.req.end_date)} ({confirm.req.days_requested} day(s)). Your decision is recorded under your name in the audit log.</p>
            <div className="flex justify-end gap-2">
              <Button variant="outline" onClick={() => setConfirm(null)}>Back</Button>
              <Button variant={confirm.decision === "approved" ? "success" : "danger"} loading={decide.isPending} onClick={() => decide.mutate({ id: confirm.req.request_id, decision: confirm.decision })}>Confirm {confirm.decision === "approved" ? "approval" : "rejection"}</Button>
            </div>
          </div>
        )}
      </Modal>
    </>
  );
}

function TeamCalendar() {
  const { user } = useAuth();
  const employees = useEmployees();
  const [month, setMonth] = useState(() => { const d = new Date(); return new Date(d.getFullYear(), d.getMonth(), 1); });
  const team = useMemo(() => {
    const all = (employees.data ?? []).filter((e) => e.status !== "inactive");
    if (isHR(user)) return all;
    if (user && isManager(user)) return all.filter((e) => e.emp_id === user.emp_id || e.manager_id === user.emp_id);
    return all.filter((e) => e.emp_id === user?.emp_id);
  }, [employees.data, user]);
  const results = useQueries({ queries: team.map((e) => ({ queryKey: ["leave-requests", e.emp_id], queryFn: () => api<LeaveRequest[]>("/api/leave/requests", { params: { emp_id: e.emp_id } }) })) });

  const off = useMemo(() => {
    const map = new Map<string, { name: string; status: string }[]>();
    results.forEach((r, i) => (r.data ?? []).filter((x) => ["approved", "pending"].includes(x.status)).forEach((x) => {
      for (let d = new Date(x.start_date + "T00:00"); isoDate(d) <= x.end_date; d.setDate(d.getDate() + 1)) {
        const key = isoDate(d);
        map.set(key, [...(map.get(key) ?? []), { name: team[i]!.name, status: x.status }]);
      }
    }));
    return map;
  }, [results, team]);

  const first = month.getDay();
  const days = new Date(month.getFullYear(), month.getMonth() + 1, 0).getDate();
  const cells = [...Array(first).fill(null), ...Array.from({ length: days }, (_, i) => i + 1)];
  return (
    <Card>
      <div className="mb-3 flex items-center justify-between">
        <Button variant="ghost" size="icon" aria-label="Previous month" onClick={() => setMonth(new Date(month.getFullYear(), month.getMonth() - 1, 1))}><ChevronLeft className="h-4 w-4" /></Button>
        <h3 className="font-semibold">{month.toLocaleDateString(undefined, { month: "long", year: "numeric" })}</h3>
        <Button variant="ghost" size="icon" aria-label="Next month" onClick={() => setMonth(new Date(month.getFullYear(), month.getMonth() + 1, 1))}><ChevronRight className="h-4 w-4" /></Button>
      </div>
      <div className="grid grid-cols-7 gap-1 text-xs">
        {["Sun", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat"].map((d) => <div key={d} className="py-1 text-center font-medium text-muted-foreground">{d}</div>)}
        {cells.map((day, i) => {
          const key = day ? isoDate(new Date(month.getFullYear(), month.getMonth(), day)) : "";
          const people = day ? off.get(key) ?? [] : [];
          return (
            <div key={i} className={cn("min-h-16 rounded-md border p-1", !day && "border-transparent")}>
              {day && <span className="text-muted-foreground">{day}</span>}
              {people.map((p, j) => <div key={j} title={`${p.name} (${p.status})`} className={cn("mt-0.5 truncate rounded px-1", p.status === "approved" ? "bg-success/20" : "bg-warning/30")}>{p.name.split(" ")[0]}</div>)}
            </div>
          );
        })}
      </div>
      <p className="mt-3 text-xs text-muted-foreground"><span className="mr-1 inline-block h-2 w-2 rounded bg-success/60" />Approved <span className="ml-3 mr-1 inline-block h-2 w-2 rounded bg-warning/70" />Pending</p>
    </Card>
  );
}

type Tab = "apply" | "mine" | "calendar" | "approvals";

export default function Leave() {
  const { user } = useAuth();
  const [tab, setTab] = useState<Tab>("apply");
  const tabs: { id: Tab; label: string }[] = [
    { id: "apply", label: "Apply" }, { id: "mine", label: "My requests" }, { id: "calendar", label: "Team calendar" },
    ...(isManagerOrHR(user) ? [{ id: "approvals" as Tab, label: "Approvals" }] : []),
  ];
  return (
    <>
      <PageHeader title="Leave" description="Apply, track requests and see who is off." />
      <Tabs tabs={tabs} value={tab} onChange={setTab} />
      {tab === "apply" && <ApplyForm onDone={() => setTab("mine")} />}
      {tab === "mine" && <MyRequests />}
      {tab === "calendar" && <TeamCalendar />}
      {tab === "approvals" && <Approvals />}
    </>
  );
}
