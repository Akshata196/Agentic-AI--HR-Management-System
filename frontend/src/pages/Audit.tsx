import { useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { Badge, EmptyState, PageHeader, QueryBoundary, Select, statusTone } from "@/components/ui";
import { DataTable } from "@/components/ui/DataTable";
import { api } from "@/lib/api";
import type { AuditEntry } from "@/lib/types";
import { formatDateTime } from "@/lib/utils";

export default function Audit() {
  const [outcome, setOutcome] = useState("");
  const query = useQuery({ queryKey: ["audit", outcome], queryFn: () => api<AuditEntry[]>("/api/audit", { params: { limit: 100, outcome } }) });
  return (
    <>
      <PageHeader title="Audit log" description="Every write action, including denied and failed attempts." actions={
        <Select aria-label="Filter by outcome" value={outcome} onChange={(e) => setOutcome(e.target.value)} className="w-40"><option value="">All outcomes</option><option value="success">Success</option><option value="denied">Denied</option><option value="failed">Failed</option></Select>} />
      <QueryBoundary query={query} isEmpty={(d) => d.length === 0} empty={<EmptyState title="No audit records" />}>
        {(rows) => <DataTable rows={rows} rowKey={(r) => r.audit_id} columns={[
          { key: "timestamp", header: "When", sortValue: (r) => r.timestamp ?? "", render: (r) => formatDateTime(r.timestamp) },
          { key: "action", header: "Action", sortValue: (r) => r.action },
          { key: "actor_id", header: "Actor", sortValue: (r) => r.actor_id ?? "" },
          { key: "entity", header: "Entity", render: (r) => `${r.entity_type} ${r.entity_id}` },
          { key: "outcome", header: "Outcome", sortValue: (r) => r.outcome, render: (r) => <Badge tone={statusTone(r.outcome)}>{r.outcome}</Badge> },
        ]} />}
      </QueryBoundary>
    </>
  );
}
