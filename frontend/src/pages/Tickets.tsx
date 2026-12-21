import { zodResolver } from "@hookform/resolvers/zod";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Plus } from "lucide-react";
import { useState } from "react";
import { useForm } from "react-hook-form";
import { toast } from "sonner";
import { z } from "zod";
import { Badge, Button, Card, EmptyState, Field, Input, Modal, PageHeader, QueryBoundary, Select, Textarea, type Tone } from "@/components/ui";
import { api } from "@/lib/api";
import { isHR, useAuth } from "@/lib/auth";
import { nameOf, useEmployees } from "@/lib/queries";
import type { Ticket } from "@/lib/types";
import { cn, formatDateTime } from "@/lib/utils";

export const STATUSES = ["Open", "In Progress", "Closed", "Rejected"] as const;
const PRIORITY_TONE: Record<string, Tone> = { low: "neutral", medium: "info", high: "warning", urgent: "danger" };
const SLA_TONE: Record<string, Tone> = { on_track: "success", met: "success", missed: "danger", breached: "danger", none: "neutral" };
const SLA_LABEL: Record<string, string> = { on_track: "On track", met: "SLA met", missed: "SLA missed", breached: "Overdue", none: "No SLA" };

export const ticketSchema = z.object({
  item: z.string().trim().min(1, "What do you need?").max(200),
  reason: z.string().trim().min(1, "Please explain why").max(2000),
  priority: z.enum(["low", "medium", "high", "urgent"]),
});
type TicketForm = z.infer<typeof ticketSchema>;

export function TicketCard({ t, canMove, onMove, owner }: { t: Ticket; canMove: boolean; onMove: (s: string) => void; owner: string }) {
  return (
    <Card className={cn("space-y-2 p-3", canMove && "cursor-grab active:cursor-grabbing")} draggable={canMove} onDragStart={(e) => e.dataTransfer.setData("text/ticket", t.ticket_id)}>
      <div className="flex items-start justify-between gap-2">
        <p className="text-sm font-medium">{t.item}</p>
        <Badge tone={PRIORITY_TONE[t.priority] ?? "neutral"}>{t.priority}</Badge>
      </div>
      <p className="line-clamp-2 text-xs text-muted-foreground">{t.reason}</p>
      <div className="flex flex-wrap items-center gap-1 text-xs">
        <Badge tone={SLA_TONE[t.sla_state] ?? "neutral"}>{SLA_LABEL[t.sla_state] ?? t.sla_state}</Badge>
        {t.due_at && <span className="text-muted-foreground">due {formatDateTime(t.due_at)}</span>}
      </div>
      <p className="text-xs text-muted-foreground">{t.ticket_id} · {owner}</p>
      {canMove && (
        <Select aria-label={`Move ${t.ticket_id}`} value={t.status} onChange={(e) => onMove(e.target.value)} className="h-8 py-1 text-xs">
          {STATUSES.map((s) => <option key={s}>{s}</option>)}
        </Select>
      )}
    </Card>
  );
}

export default function Tickets() {
  const { user } = useAuth();
  const qc = useQueryClient();
  const employees = useEmployees();
  const [open, setOpen] = useState(false);
  const query = useQuery({ queryKey: ["tickets"], queryFn: () => api<Ticket[]>("/api/tickets") });
  const form = useForm<TicketForm>({ resolver: zodResolver(ticketSchema), defaultValues: { item: "", reason: "", priority: "medium" } });
  const errors = form.formState.errors;

  const create = useMutation({
    mutationFn: (v: TicketForm) => api("/api/tickets", { method: "POST", body: v, idempotent: true }),
    onSuccess: () => { toast.success("Ticket created."); setOpen(false); form.reset(); void qc.invalidateQueries({ queryKey: ["tickets"] }); },
    onError: (e: Error) => toast.error(e.message),
  });
  const move = useMutation({
    mutationFn: (v: { id: string; status: string }) => api(`/api/tickets/${v.id}/status`, { method: "PATCH", body: { status: v.status } }),
    onSuccess: () => { toast.success("Status updated."); void qc.invalidateQueries({ queryKey: ["tickets"] }); },
    onError: (e: Error) => toast.error(e.message),
  });

  return (
    <>
      <PageHeader title="Tickets" description="IT and HR requests with priority and SLA." actions={<Button onClick={() => setOpen(true)}><Plus className="h-4 w-4" />New ticket</Button>} />
      <p className="mb-3 text-sm text-muted-foreground">{isHR(user) ? "Drag a card to another column (or use the dropdown on the card) to change its status." : "Only HR can change ticket status. You can create tickets and follow their progress here."}</p>
      <QueryBoundary query={query} isEmpty={(d) => d.length === 0} empty={<EmptyState title="No tickets" hint="Create one for a laptop, access or any request." />}>
        {(rows) => (
          <div className="grid gap-4 md:grid-cols-2 xl:grid-cols-4">
            {STATUSES.map((status) => {
              const col = rows.filter((t) => t.status === status);
              return (
                <section key={status} aria-label={status} className="rounded-xl bg-muted/50 p-3" onDragOver={(e) => { if (isHR(user)) e.preventDefault(); }}
                  onDrop={(e) => { const id = e.dataTransfer.getData("text/ticket"); const t = rows.find((x) => x.ticket_id === id); if (isHR(user) && t && t.status !== status) move.mutate({ id, status }); }}>
                  <h2 className={cn("mb-3 flex items-center justify-between text-sm font-semibold")}>{status}<Badge>{col.length}</Badge></h2>
                  <div className="space-y-2">
                    {col.length === 0 && <p className="py-4 text-center text-xs text-muted-foreground">Empty</p>}
                    {col.map((t) => <TicketCard key={t.ticket_id} t={t} canMove={isHR(user)} owner={nameOf(employees.data, t.emp_id)} onMove={(s) => move.mutate({ id: t.ticket_id, status: s })} />)}
                  </div>
                </section>
              );
            })}
          </div>
        )}
      </QueryBoundary>
      <Modal open={open} title="New ticket" onClose={() => setOpen(false)}>
        <form className="space-y-3" noValidate onSubmit={form.handleSubmit((v) => create.mutate(v))}>
          <Field label="What do you need?" error={errors.item?.message}><Input {...form.register("item")} /></Field>
          <Field label="Why?" error={errors.reason?.message}><Textarea {...form.register("reason")} /></Field>
          <Field label="Priority" hint="Higher priority means a shorter SLA."><Select {...form.register("priority")}><option value="low">Low</option><option value="medium">Medium</option><option value="high">High</option><option value="urgent">Urgent</option></Select></Field>
          <div className="flex justify-end gap-2"><Button type="button" variant="outline" onClick={() => setOpen(false)}>Cancel</Button><Button type="submit" loading={create.isPending}>Create</Button></div>
        </form>
      </Modal>
    </>
  );
}
