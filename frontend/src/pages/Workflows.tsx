import { zodResolver } from "@hookform/resolvers/zod";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { CheckCircle2, Circle, Loader2, XCircle } from "lucide-react";
import { useState } from "react";
import { useSearchParams } from "react-router-dom";
import { useForm } from "react-hook-form";
import { toast } from "sonner";
import { z } from "zod";
import { Badge, Button, Card, CardTitle, EmptyState, Field, Input, Modal, PageHeader, QueryBoundary, Select, statusTone } from "@/components/ui";
import { api } from "@/lib/api";
import { isHR, useAuth } from "@/lib/auth";
import { nameOf, useEmployees } from "@/lib/queries";
import type { WorkflowRun } from "@/lib/types";
import { formatDateTime } from "@/lib/utils";

export const onboardSchema = z.object({
  name: z.string().trim().min(1, "Enter the new hire's name").max(100),
  email: z.string().trim().email("Enter a valid e-mail").refine((v) => v.toLowerCase().endsWith("@atliq.com"), "Use a company address ending in @atliq.com").or(z.literal("")),
  title: z.string().max(100),
  department: z.string().max(100),
  manager_id: z.string().optional(),
  intro_meeting_at: z.string().optional(),
}).refine((v) => !v.intro_meeting_at || !!v.manager_id, { path: ["manager_id"], message: "Choose a manager to hold the intro meeting" });
type OnboardForm = z.infer<typeof onboardSchema>;

function StepIcon({ status }: { status: string }) {
  if (status === "completed") return <CheckCircle2 className="h-5 w-5 text-success" aria-label="completed" />;
  if (status === "failed") return <XCircle className="h-5 w-5 text-danger" aria-label="failed" />;
  if (status === "running" || status === "retrying") return <Loader2 className="h-5 w-5 animate-spin text-primary" aria-label={status} />;
  return <Circle className="h-5 w-5 text-muted-foreground" aria-label={status} />;
}

export function RunDetail({ runId }: { runId: number }) {
  const query = useQuery({ queryKey: ["workflow", runId], queryFn: () => api<WorkflowRun>(`/api/workflows/${runId}`) });
  return (
    <QueryBoundary query={query}>
      {(run) => (
        <div>
          {run.error && <p role="alert" className="mb-3 rounded-md bg-danger/10 p-2 text-sm text-danger">{run.error}</p>}
          <ol className="space-y-3">
            {(run.steps ?? []).map((s) => (
              <li key={s.seq} className="flex gap-3">
                <StepIcon status={s.status} />
                <div className="text-sm">
                  <p className="font-medium">{s.name.replace(/_/g, " ")} <Badge tone={statusTone(s.status)}>{s.status}</Badge>{s.attempts > 1 && <span className="ml-2 text-xs text-muted-foreground">{s.attempts} attempts</span>}</p>
                  {s.last_error && <p className="text-xs text-danger">{s.last_error}</p>}
                </div>
              </li>
            ))}
          </ol>
        </div>
      )}
    </QueryBoundary>
  );
}

export default function Workflows() {
  const { user } = useAuth();
  const qc = useQueryClient();
  const employees = useEmployees();
  const [selected, setSelected] = useState<number | null>(null);
  const [params] = useSearchParams();
  const [onboardOpen, setOnboardOpen] = useState(params.get("new") === "1" && isHR(user));
  const [offId, setOffId] = useState("");
  const query = useQuery({ queryKey: ["workflows"], queryFn: () => api<WorkflowRun[]>("/api/workflows"), refetchInterval: 15_000 });
  const form = useForm<OnboardForm>({ resolver: zodResolver(onboardSchema), defaultValues: { name: "", email: "", title: "", department: "", manager_id: "", intro_meeting_at: "" } });
  const errors = form.formState.errors;

  const onboard = useMutation({
    mutationFn: (v: OnboardForm) => api<WorkflowRun>("/api/workflows/onboarding", { method: "POST", body: { name: v.name, email: v.email || null, title: v.title || null, department: v.department || null, manager_id: v.manager_id || null, intro_meeting_at: v.intro_meeting_at ? `${v.intro_meeting_at}:00` : null } }),
    onSuccess: (run) => { toast[run.status === "completed" ? "success" : "error"](`Onboarding ${run.status}.`); setOnboardOpen(false); form.reset(); setSelected(run.run_id); void qc.invalidateQueries({ queryKey: ["workflows"] }); void qc.invalidateQueries({ queryKey: ["employees"] }); void qc.invalidateQueries({ predicate: (q) => String(q.queryKey[0]).startsWith("r-") }); void qc.invalidateQueries({ queryKey: ["tickets"] }); },
    onError: (e: Error) => toast.error(e.message),
  });
  const offboard = useMutation({
    mutationFn: () => api<WorkflowRun>("/api/workflows/offboarding", { method: "POST", body: { emp_id: offId } }),
    onSuccess: (run) => { toast[run.status === "completed" ? "success" : "error"](`Offboarding ${run.status}.`); setSelected(run.run_id); void qc.invalidateQueries({ queryKey: ["workflows"] }); void qc.invalidateQueries({ queryKey: ["employees"] }); void qc.invalidateQueries({ predicate: (q) => String(q.queryKey[0]).startsWith("r-") }); void qc.invalidateQueries({ queryKey: ["tickets"] }); },
    onError: (e: Error) => toast.error(e.message),
  });

  return (
    <>
      <PageHeader title="Workflows" description="Onboarding and offboarding run as fixed step-by-step processes with retries and rollback." actions={isHR(user) ? <Button onClick={() => setOnboardOpen(true)}>Start onboarding</Button> : <Badge>Only HR can start onboarding or offboarding</Badge>} />
      <div className="grid gap-4 lg:grid-cols-2">
        <Card>
          <CardTitle>Recent runs</CardTitle>
          <QueryBoundary query={query} isEmpty={(d) => d.length === 0} empty={<EmptyState title="No workflows yet" />}>
            {(runs) => (
              <ul className="space-y-2">
                {runs.map((r) => (
                  <li key={r.run_id}>
                    <button onClick={() => setSelected(r.run_id)} className="flex w-full cursor-pointer items-center justify-between rounded-md border px-3 py-2 text-left text-sm hover:bg-muted">
                      <span><span className="font-medium capitalize">{r.kind}</span> · {nameOf(employees.data, r.subject_emp_id)}<span className="block text-xs text-muted-foreground">{formatDateTime(r.created_at)}</span></span>
                      <Badge tone={statusTone(r.status)}>{r.status}</Badge>
                    </button>
                  </li>
                ))}
              </ul>
            )}
          </QueryBoundary>
        </Card>
        <Card>
          <CardTitle>{selected ? `Run #${selected}` : "Run details"}</CardTitle>
          {selected ? <RunDetail runId={selected} /> : <EmptyState title="Select a run" hint="See each step, retries and errors." />}
        </Card>
      </div>
      {isHR(user) && (
        <Card className="mt-4">
          <CardTitle>Start offboarding</CardTitle>
          <div className="flex flex-wrap items-end gap-2">
            <Field label="Employee"><Select value={offId} onChange={(e) => setOffId(e.target.value)} className="w-64"><option value="">Choose…</option>{(employees.data ?? []).filter((e) => e.status === "active" && e.emp_id !== user?.emp_id).map((e) => <option key={e.emp_id} value={e.emp_id}>{e.name} ({e.emp_id})</option>)}</Select></Field>
            <Button variant="danger" disabled={!offId} loading={offboard.isPending} onClick={() => { if (window.confirm("Start offboarding? This deactivates the employee.")) offboard.mutate(); }}>Start offboarding</Button>
          </div>
        </Card>
      )}
      <Modal open={onboardOpen} title="Start onboarding" onClose={() => setOnboardOpen(false)}>
        <form className="space-y-3" noValidate onSubmit={form.handleSubmit((v) => onboard.mutate(v))}>
          <Field label="Name" error={errors.name?.message}><Input {...form.register("name")} /></Field>
          <Field label="E-mail" error={errors.email?.message} hint="Must end with @atliq.com. Without an e-mail the welcome e-mail step is skipped."><Input type="email" {...form.register("email")} /></Field>
          <div className="grid grid-cols-2 gap-2"><Field label="Title"><Input {...form.register("title")} /></Field><Field label="Department"><Input {...form.register("department")} /></Field></div>
          <Field label="Manager" error={errors.manager_id?.message} hint="Without a manager the manager e-mail and intro meeting steps are skipped."><Select {...form.register("manager_id")}><option value="">No manager</option>{(employees.data ?? []).filter((e) => e.status === "active").map((e) => <option key={e.emp_id} value={e.emp_id}>{e.name} ({e.title ?? e.emp_id})</option>)}</Select></Field>
          <Field label="Intro meeting (optional, UTC)" hint="Held by the manager with the new hire."><Input type="datetime-local" {...form.register("intro_meeting_at")} /></Field>
          <div className="flex justify-end gap-2"><Button type="button" variant="outline" onClick={() => setOnboardOpen(false)}>Cancel</Button><Button type="submit" loading={onboard.isPending}>Start</Button></div>
        </form>
      </Modal>
    </>
  );
}
