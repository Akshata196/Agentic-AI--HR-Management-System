import { zodResolver } from "@hookform/resolvers/zod";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useState } from "react";
import { useForm } from "react-hook-form";
import { toast } from "sonner";
import { z } from "zod";
import { Badge, Button, Card, CardTitle, EmptyState, Field, Input, PageHeader, QueryBoundary, Select } from "@/components/ui";
import { api } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { nameOf, useEmployees } from "@/lib/queries";
import type { Meeting, Slot } from "@/lib/types";
import { cn, isoDate } from "@/lib/utils";

export const meetingSchema = z.object({
  topic: z.string().trim().min(1, "Enter a topic").max(200, "Topic is too long"),
  meeting_dt: z.string().min(1, "Choose a date and time"),
  duration_minutes: z.coerce.number().int().min(5, "At least 5 minutes").max(480, "At most 8 hours"),
});
type MeetingForm = z.input<typeof meetingSchema>;

function Agenda() {
  const { user } = useAuth();
  const employees = useEmployees();
  const query = useQuery({ queryKey: ["meetings", user?.emp_id], queryFn: () => api<Meeting[]>("/api/meetings") });
  return (
    <Card>
      <CardTitle>My calendar</CardTitle>
      <QueryBoundary query={query} isEmpty={(d) => d.length === 0} empty={<EmptyState title="No meetings" hint="Schedule one with the form." />}>
        {(rows) => {
          const sorted = [...rows].sort((a, b) => a.date.localeCompare(b.date));
          const groups = new Map<string, Meeting[]>();
          sorted.forEach((m) => groups.set(m.date.slice(0, 10), [...(groups.get(m.date.slice(0, 10)) ?? []), m]));
          const today = isoDate(new Date());
          return (
            <div className="space-y-4">
              {[...groups.entries()].map(([day, items]) => (
                <div key={day}>
                  <h4 className={cn("mb-1 text-sm font-semibold", day === today && "text-primary")}>{new Date(day + "T00:00").toLocaleDateString(undefined, { weekday: "long", day: "numeric", month: "short" })}{day === today && " · today"}</h4>
                  <ul className="space-y-1">
                    {items.map((m) => (
                      <li key={m.meeting_id} className="rounded-md border-l-4 border-primary bg-muted px-3 py-2 text-sm">
                        <span className="font-medium">{new Date(m.date).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" })}</span> · {m.topic} <span className="text-muted-foreground">({m.duration_minutes} min)</span>
                        <div className="mt-1 flex flex-wrap gap-1">{m.attendees.map((a) => <Badge key={a}>{nameOf(employees.data, a)}</Badge>)}</div>
                      </li>
                    ))}
                  </ul>
                </div>
              ))}
            </div>
          );
        }}
      </QueryBoundary>
    </Card>
  );
}

function SlotFinder({ onPick, people, setPeople }: { onPick: (slot: Slot) => void; people: string[]; setPeople: (p: string[]) => void }) {
  const { user } = useAuth();
  const employees = useEmployees();
  const today = new Date();
  const [from, setFrom] = useState(isoDate(today));
  const [to, setTo] = useState(isoDate(new Date(today.getTime() + 6 * 86400000)));
  const [duration, setDuration] = useState(30);
  const find = useMutation({
    mutationFn: () => api<{ timezone: string; slots: Slot[] }>("/api/meetings/free-slots", { method: "POST", body: { emp_ids: [user!.emp_id, ...people], from_date: from, to_date: to, duration_minutes: duration, max_slots: 12 } }),
    onError: (e: Error) => toast.error(e.message),
  });
  return (
    <Card>
      <CardTitle>Find a free slot</CardTitle>
      <div className="space-y-3">
        <Field label="Who should attend?">
          <Select multiple className="h-28" value={people} onChange={(e) => setPeople([...e.target.selectedOptions].map((o) => o.value))}>
            {(employees.data ?? []).filter((e) => e.emp_id !== user?.emp_id && e.status === "active").map((e) => <option key={e.emp_id} value={e.emp_id}>{e.name}</option>)}
          </Select>
        </Field>
        <div className="grid grid-cols-3 gap-2">
          <Field label="From"><Input type="date" value={from} onChange={(e) => setFrom(e.target.value)} /></Field>
          <Field label="To"><Input type="date" value={to} onChange={(e) => setTo(e.target.value)} /></Field>
          <Field label="Minutes"><Input type="number" min={5} max={480} value={duration} onChange={(e) => setDuration(Number(e.target.value))} /></Field>
        </div>
        <Button onClick={() => find.mutate()} loading={find.isPending} disabled={to < from}>Find slots</Button>
        {find.data && (find.data.slots.length === 0 ? <p className="text-sm text-muted-foreground">No common free time in that range. Try more days.</p> :
          <div>
            <p className="mb-1 text-xs text-muted-foreground">Times shown in {find.data.timezone}. Click one to use it.</p>
            <div className="flex flex-wrap gap-2">
              {find.data.slots.map((s) => <Button key={s.start_utc} size="sm" variant="outline" onClick={() => onPick(s)}>{new Date(s.start_local).toLocaleString(undefined, { weekday: "short", day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" })}</Button>)}
            </div>
          </div>)}
      </div>
    </Card>
  );
}

function ScheduleForm({ picked, attendees }: { picked: Slot | null; attendees: string[] }) {
  const qc = useQueryClient();
  const { user } = useAuth();
  const form = useForm<MeetingForm>({ resolver: zodResolver(meetingSchema), defaultValues: { topic: "", meeting_dt: "", duration_minutes: 30 } });
  const errors = form.formState.errors;
  useEffect(() => { if (picked) form.setValue("meeting_dt", picked.start_utc.slice(0, 16)); }, [picked, form]);
  const save = useMutation({
    mutationFn: (v: MeetingForm) => api<{ message: string }>("/api/meetings", { method: "POST", idempotent: true, body: { ...v, duration_minutes: Number(v.duration_minutes), attendee_ids: attendees, emp_id: user?.emp_id } }),
    onSuccess: (r) => { toast.success(r.message); form.reset(); void qc.invalidateQueries({ queryKey: ["meetings"] }); },
    onError: (e: Error) => toast.error(e.message),
  });
  return (
    <Card>
      <CardTitle>Schedule a meeting</CardTitle>
      <form className="space-y-3" noValidate onSubmit={form.handleSubmit((v) => save.mutate(v))}>
        <Field label="Topic" error={errors.topic?.message}><Input {...form.register("topic")} /></Field>
        <p className="text-xs text-muted-foreground">Attendees: {attendees.length ? `${attendees.length} selected in the finder` : "just you (pick people in the finder above)"}</p>
        <div className="grid grid-cols-2 gap-2">
          <Field label="Start (UTC)" error={errors.meeting_dt?.message} hint="Slots from the finder are in UTC"><Input type="datetime-local" {...form.register("meeting_dt")} /></Field>
          <Field label="Minutes" error={errors.duration_minutes?.message}><Input type="number" {...form.register("duration_minutes")} /></Field>
        </div>
        <Button type="submit" loading={save.isPending}>Schedule</Button>
      </form>
    </Card>
  );
}

export default function Meetings() {
  const [picked, setPicked] = useState<Slot | null>(null);
  const [people, setPeople] = useState<string[]>([]);
  return (
    <>
      <PageHeader title="Meetings" description="Your calendar and a finder for times everyone is free." />
      <div className="grid gap-4 lg:grid-cols-2">
        <Agenda />
        <div className="space-y-4"><SlotFinder onPick={setPicked} people={people} setPeople={setPeople} /><ScheduleForm picked={picked} attendees={people} /></div>
      </div>
    </>
  );
}
