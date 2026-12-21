import { useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { Badge, Card, EmptyState, Modal, PageHeader, QueryBoundary, statusTone } from "@/components/ui";
import { DataTable } from "@/components/ui/DataTable";
import { api } from "@/lib/api";
import type { OutboxEntry } from "@/lib/types";
import { formatDateTime } from "@/lib/utils";

export default function Outbox() {
  const [open, setOpen] = useState<OutboxEntry | null>(null);
  const query = useQuery({ queryKey: ["outbox"], queryFn: () => api<OutboxEntry[]>("/api/outbox", { params: { limit: 100 } }) });
  return (
    <>
      <PageHeader title="Email outbox" description="In demo mode e-mails are saved here instead of being sent." />
      <QueryBoundary query={query} isEmpty={(d) => d.length === 0} empty={<EmptyState title="Outbox is empty" />}>
        {(rows) => <DataTable rows={rows} rowKey={(r) => r.id} onRowClick={setOpen} columns={[
          { key: "created_at", header: "When", sortValue: (r) => r.created_at ?? "", render: (r) => formatDateTime(r.created_at) },
          { key: "to", header: "To", render: (r) => r.to_emails.join(", ") },
          { key: "subject", header: "Subject", sortValue: (r) => r.subject },
          { key: "status", header: "Status", sortValue: (r) => r.status, render: (r) => <Badge tone={statusTone(r.status)}>{r.status}</Badge> },
          { key: "mode", header: "Mode" },
        ]} />}
      </QueryBoundary>
      <Modal open={open !== null} title={open?.subject ?? ""} onClose={() => setOpen(null)}>
        {open && <Card className="border-0 p-0 shadow-none"><p className="mb-2 text-xs text-muted-foreground">To: {open.to_emails.join(", ")}</p>{open.last_error && <p role="alert" className="mb-2 text-sm text-danger">{open.last_error}</p>}
          {/* Body is shown as plain text, never rendered as HTML (document text is data). */}
          <pre className="whitespace-pre-wrap text-sm">{open.body}</pre></Card>}
      </Modal>
    </>
  );
}
