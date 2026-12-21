import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { FileUp, RefreshCw } from "lucide-react";
import { useRef, useState } from "react";
import { toast } from "sonner";
import { Badge, Button, Card, CardTitle, EmptyState, Field, Input, Modal, PageHeader, QueryBoundary } from "@/components/ui";
import { DataTable } from "@/components/ui/DataTable";
import { api } from "@/lib/api";

interface PolicyRow { name: string; title: string; size_bytes: number }
interface IndexStatus { documents: number; passages_expected: number; passages_indexed: number; up_to_date: boolean; embedder: string; store: string }

const NAME_OK = /^[a-z0-9][a-z0-9_-]{0,63}$/;
const MAX_BYTES = 200_000;

/** Suggest a policy name from a file name: "Travel Policy.md" -> "travel-policy". */
export const nameFromFile = (file: string) => file.replace(/\.(md|markdown|txt)$/i, "").toLowerCase().replace(/[^a-z0-9_-]+/g, "-").replace(/^-+|-+$/g, "").slice(0, 64);

/** Check an upload before sending it (the server checks again). Returns an error text or null. */
export function validateUpload(name: string, content: string): string | null {
  if (!NAME_OK.test(name)) return "Name: lower-case letters, digits, '-' or '_' (max 64), e.g. travel-policy.";
  if (content.trim().length < 30) return "The document is too short to be a policy.";
  if (new Blob([content]).size > MAX_BYTES) return "The document is too large (limit 200 KB).";
  return null;
}

export default function Policies() {
  const qc = useQueryClient();
  const fileInput = useRef<HTMLInputElement>(null);
  const [view, setView] = useState<string | null>(null);
  const [name, setName] = useState("");
  const [content, setContent] = useState("");
  const [error, setError] = useState<string | null>(null);

  const list = useQuery({ queryKey: ["policies"], queryFn: () => api<PolicyRow[]>("/api/policies") });
  const status = useQuery({ queryKey: ["policies", "index"], queryFn: () => api<IndexStatus>("/api/policies/index/status") });
  const doc = useQuery({ queryKey: ["policies", view], enabled: view !== null, queryFn: () => api<{ title: string; content: string }>(`/api/policies/${view}`) });
  const refresh = () => { void qc.invalidateQueries({ queryKey: ["policies"] }); };

  const reindex = useMutation({
    mutationFn: () => api<{ passages: number }>("/api/policies/index", { method: "POST" }),
    onSuccess: (r) => { toast.success(`Index rebuilt: ${r.passages} passages.`); refresh(); },
    onError: (e: Error) => toast.error(e.message),
  });
  const upload = useMutation({
    mutationFn: () => api<{ replaced: boolean; passages: number | null }>(`/api/policies/${name}`, { method: "PUT", body: { content } }),
    onSuccess: (r) => { toast.success(`${r.replaced ? "Updated" : "Added"} '${name}' and re-indexed.`); setName(""); setContent(""); if (fileInput.current) fileInput.current.value = ""; refresh(); },
    onError: (e: Error) => toast.error(e.message),
  });
  const exists = list.data?.some((p) => p.name === name);

  async function onFile(file: File | undefined) {
    if (!file) return;
    if (file.size > MAX_BYTES) { setError("The file is too large (limit 200 KB)."); return; }
    setContent(await file.text());
    setName((n) => n || nameFromFile(file.name));
    setError(null);
  }
  function submit() {
    const problem = validateUpload(name, content);
    setError(problem);
    if (!problem) upload.mutate();
  }

  return (
    <>
      <PageHeader title="HR policies" description="The Policy agent answers questions only from these documents. Upload a Markdown file; it is re-indexed straight away."
        actions={<Button variant="outline" onClick={() => reindex.mutate()} loading={reindex.isPending}><RefreshCw className="h-4 w-4" aria-hidden /> Re-index</Button>} />

      <Card className="mb-4" aria-label="Search index">
        <CardTitle>Search index</CardTitle>
        {status.data ? (
          <p className="mt-2 flex flex-wrap items-center gap-2 text-sm text-muted-foreground">
            <Badge tone={status.data.up_to_date ? "success" : "warning"}>{status.data.up_to_date ? "Up to date" : "Needs re-index"}</Badge>
            {status.data.documents} documents · {status.data.passages_indexed} of {status.data.passages_expected} passages indexed · {status.data.embedder} · {status.data.store}
          </p>
        ) : <p className="mt-2 text-sm text-muted-foreground">{status.isError ? "Could not read the index status." : "Loading…"}</p>}
        {!status.data?.up_to_date && status.data && <p className="mt-1 text-xs text-muted-foreground">It rebuilds by itself on the next policy question; the first one can take a while.</p>}
      </Card>

      <QueryBoundary query={list} isEmpty={(d) => d.length === 0} empty={<EmptyState title="No policy documents yet" hint="Upload one below." />}>
        {(rows) => <DataTable rows={rows} rowKey={(r) => r.name} onRowClick={(r) => setView(r.name)} columns={[
          { key: "title", header: "Policy", sortValue: (r) => r.title },
          { key: "name", header: "File", render: (r) => `${r.name}.md`, sortValue: (r) => r.name },
          { key: "size_bytes", header: "Size", sortValue: (r) => r.size_bytes, render: (r) => `${(r.size_bytes / 1000).toFixed(1)} KB` },
        ]} />}
      </QueryBoundary>

      <Card className="mt-4">
        <CardTitle>Upload or replace a policy</CardTitle>
        <form className="mt-3 grid gap-3" onSubmit={(e) => { e.preventDefault(); submit(); }}>
          <Field label="Markdown file" hint="Start with '# Title' and use '## Section' headings: each section becomes one searchable passage.">
            <Input ref={fileInput} type="file" accept=".md,.markdown,.txt,text/markdown,text/plain" onChange={(e) => void onFile(e.target.files?.[0])} />
          </Field>
          <Field label="Name" hint="Lower-case letters, digits, '-' or '_'. Using an existing name replaces that document.">
            <Input value={name} onChange={(e) => setName(e.target.value)} placeholder="travel-policy" maxLength={64} />
          </Field>
          {exists && <p role="status" className="text-sm text-warning">A document called '{name}' exists and will be replaced.</p>}
          {content && <p className="text-xs text-muted-foreground">{content.length.toLocaleString()} characters ready to upload.</p>}
          {error && <p role="alert" className="text-sm text-danger">{error}</p>}
          <div><Button type="submit" loading={upload.isPending}><FileUp className="h-4 w-4" aria-hidden /> {exists ? "Replace and re-index" : "Upload and re-index"}</Button></div>
        </form>
      </Card>

      <Modal open={view !== null} title={doc.data?.title ?? "Policy"} onClose={() => setView(null)}>
        {/* Shown as plain text, never rendered as HTML (document text is data). */}
        {doc.isLoading ? <p className="text-sm text-muted-foreground">Loading…</p> : <pre className="max-h-[60vh] overflow-auto whitespace-pre-wrap text-sm">{doc.data?.content}</pre>}
      </Modal>
    </>
  );
}
