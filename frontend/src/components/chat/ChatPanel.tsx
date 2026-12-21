import { useQueryClient } from "@tanstack/react-query";
import { Bot, Check, CircleAlert, FileText, Loader2, Send, Wrench, X } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { toast } from "sonner";
import { Badge, Button } from "@/components/ui";
import { api, streamChat, type ChatEvent, type PolicySource } from "@/lib/api";
import { cn } from "@/lib/utils";

interface ToolStep { id: string; name: string; args: Record<string, unknown>; ok?: boolean; summary?: string }
interface Proposal { token: string; tool: string; summary: string; state: "open" | "running" | "done" | "declined" | "failed"; note?: string }
export interface ChatMessage {
  id: number;
  role: "user" | "assistant";
  content: string;
  steps?: ToolStep[];
  proposal?: Proposal;
  sources?: PolicySource[];
  error?: boolean;
}

/** Apply one streamed event to the assistant message being built. */
export function applyEvent(msg: ChatMessage, e: ChatEvent): ChatMessage {
  switch (e.type) {
    case "tool_call":
      return { ...msg, steps: [...(msg.steps ?? []), { id: e.id, name: e.name, args: e.args }] };
    case "tool_result":
      return {
        ...msg,
        steps: (msg.steps ?? []).map((s) => (s.id === e.id ? { ...s, ok: e.ok, summary: e.summary } : s)),
        sources: e.sources?.length ? [...(msg.sources ?? []), ...e.sources.filter((n) => !(msg.sources ?? []).some((o) => o.policy === n.policy && o.section === n.section))] : msg.sources,
      };
    case "confirmation_required":
      return { ...msg, proposal: { token: e.token, tool: e.tool, summary: e.summary, state: "open" } };
    case "message":
      return { ...msg, content: e.content };
    case "error":
      return { ...msg, content: e.message, error: true };
    default:
      return msg;
  }
}

const label = (name: string) => name.replace(/_/g, " ");

export function ToolTimeline({ steps }: { steps: ToolStep[] }) {
  return (
    <ol aria-label="Tool calls" className="mb-2 space-y-1 border-l-2 pl-3 text-xs text-muted-foreground">
      {steps.map((s) => (
        <li key={s.id} className="flex items-start gap-1.5">
          {s.ok === undefined ? <Loader2 className="mt-0.5 h-3 w-3 shrink-0 animate-spin" aria-label="running" />
            : s.ok ? <Check className="mt-0.5 h-3 w-3 shrink-0 text-success" aria-label="ok" />
            : <CircleAlert className="mt-0.5 h-3 w-3 shrink-0 text-danger" aria-label="failed" />}
          <span><Wrench className="mr-1 inline h-3 w-3" aria-hidden /><span className="font-medium text-foreground">{label(s.name)}</span>
            {s.summary && <span className="block break-words opacity-80" title={s.summary}>{s.summary.length > 140 ? s.summary.slice(0, 140) + "…" : s.summary}</span>}
          </span>
        </li>
      ))}
    </ol>
  );
}

/** "Source chips": which policy sections the answer came from. Passage text is shown as plain text only. */
export function SourceChips({ sources }: { sources: PolicySource[] }) {
  return (
    <div className="mt-2">
      <p className="mb-1 text-xs font-medium text-muted-foreground">Sources</p>
      <ul aria-label="Sources" className="flex flex-wrap gap-1.5">
        {sources.map((s) => (
          <li key={`${s.policy}-${s.section}`}>
            <span title={s.text} className="inline-flex items-center gap-1 rounded-full border bg-card px-2 py-0.5 text-xs">
              <FileText className="h-3 w-3 text-primary" aria-hidden />{s.title} · {s.section}
            </span>
          </li>
        ))}
      </ul>
    </div>
  );
}

export function ConfirmCard({ proposal, onDecide }: { proposal: Proposal; onDecide: (approve: boolean) => void }) {
  return (
    <div role="group" aria-label="Confirm action" className="mt-2 rounded-lg border border-warning/50 bg-warning/10 p-3 text-sm">
      <div className="mb-1 flex items-center gap-2"><Badge tone="warning">Needs your confirmation</Badge></div>
      <p className="font-medium">{proposal.summary}</p>
      {proposal.state === "open" && (
        <div className="mt-2 flex gap-2">
          <Button size="sm" variant="success" onClick={() => onDecide(true)}>Confirm</Button>
          <Button size="sm" variant="outline" onClick={() => onDecide(false)}>Cancel</Button>
        </div>
      )}
      {proposal.state === "running" && <p className="mt-2 text-xs text-muted-foreground">Working…</p>}
      {proposal.state === "done" && <p className="mt-2 text-xs text-success">✓ {proposal.note ?? "Done."}</p>}
      {proposal.state === "declined" && <p className="mt-2 text-xs text-muted-foreground">Cancelled. Nothing was changed.</p>}
      {proposal.state === "failed" && <p role="alert" className="mt-2 text-xs text-danger">{proposal.note}</p>}
    </div>
  );
}

function Bubble({ msg, onDecide }: { msg: ChatMessage; onDecide: (approve: boolean) => void }) {
  const mine = msg.role === "user";
  return (
    <div className={cn("flex", mine ? "justify-end" : "justify-start")}>
      <div className={cn("max-w-[90%] rounded-2xl px-3 py-2 text-sm", mine ? "bg-primary text-primary-foreground" : msg.error ? "border border-danger/30 bg-danger/10" : "bg-muted")}>
        {msg.steps && msg.steps.length > 0 && <ToolTimeline steps={msg.steps} />}
        {msg.content && <p className="whitespace-pre-wrap break-words">{msg.content}</p>}
        {msg.sources && msg.sources.length > 0 && <SourceChips sources={msg.sources} />}
        {msg.proposal && <ConfirmCard proposal={msg.proposal} onDecide={onDecide} />}
      </div>
    </div>
  );
}

const WIDTH_KEY = "hr_chat_width";
const MIN_W = 320;
const clampWidth = (w: number) => Math.max(MIN_W, Math.min(w, Math.max(MIN_W, Math.min(900, window.innerWidth - 320))));

/** Panel width the user dragged to (remembered between visits). */
function useChatWidth() {
  const [width, setWidthState] = useState<number>(() => clampWidth(Number(localStorage.getItem(WIDTH_KEY)) || 420));
  const setWidth = (w: number) => {
    const next = clampWidth(w);
    setWidthState(next);
    localStorage.setItem(WIDTH_KEY, String(next));
  };
  return [width, setWidth] as const;
}

const SUGGESTIONS = ["What is my leave balance?", "How many days can I work from home?", "Show my open tickets"];

export function ChatPanel({ open, onClose }: { open: boolean; onClose: () => void }) {
  const qc = useQueryClient();
  const [messages, setMessages] = useState<ChatMessage[]>([]);
  const [input, setInput] = useState("");
  const [busy, setBusy] = useState(false);
  const [width, setWidth] = useChatWidth();
  const nextId = useRef(1);
  const bottom = useRef<HTMLDivElement>(null);

  useEffect(() => { bottom.current?.scrollIntoView?.({ block: "end" }); }, [messages, open]);

  const patch = (id: number, fn: (m: ChatMessage) => ChatMessage) => setMessages((all) => all.map((m) => (m.id === id ? fn(m) : m)));

  async function send(text: string) {
    const content = text.trim();
    if (!content || busy) return;
    const history = [...messages.filter((m) => m.content).map((m) => ({ role: m.role, content: m.content })), { role: "user" as const, content }];
    const assistantId = nextId.current + 1;
    setMessages((all) => [...all, { id: nextId.current, role: "user", content }, { id: assistantId, role: "assistant", content: "", steps: [] }]);
    nextId.current += 2;
    setInput("");
    setBusy(true);
    try {
      await streamChat(history, (e) => patch(assistantId, (m) => applyEvent(m, e)));
    } catch (err) {
      patch(assistantId, (m) => ({ ...m, content: err instanceof Error ? err.message : "Something went wrong.", error: true }));
    } finally {
      setBusy(false);
    }
  }

  async function decide(id: number, token: string, approve: boolean) {
    patch(id, (m) => ({ ...m, proposal: m.proposal && { ...m.proposal, state: "running" } }));
    try {
      const res = await api<{ status: string; message: string }>("/api/chat/confirm", { method: "POST", body: { token, approve } });
      const done = res.status === "done";
      patch(id, (m) => ({ ...m, proposal: m.proposal && { ...m.proposal, state: done ? "done" : "declined", note: res.message } }));
      if (done) {
        toast.success("Done");
        await qc.invalidateQueries(); // refresh whatever page is open
      }
    } catch (err) {
      const note = err instanceof Error ? err.message : "Could not run the action.";
      patch(id, (m) => ({ ...m, proposal: m.proposal && { ...m.proposal, state: "failed", note } }));
    }
  }

  // Always mounted (so the conversation survives closing); docked as a full-height side panel.
  return (
    <aside aria-label="HR Assistant Agent" hidden={!open} style={{ "--chat-w": `${width}px` } as React.CSSProperties}
      className="fixed inset-0 z-40 flex flex-col bg-card sm:static sm:inset-auto sm:sticky sm:top-0 sm:h-screen sm:w-[var(--chat-w)] sm:shrink-0 sm:border-l">
      <div role="separator" aria-orientation="vertical" aria-label="Resize assistant (drag, or use arrow keys)" aria-valuenow={width} aria-valuemin={MIN_W} tabIndex={0}
        className="absolute inset-y-0 left-0 z-10 hidden w-2 -translate-x-1/2 cursor-col-resize touch-none hover:bg-primary/40 focus-visible:bg-primary/60 sm:block"
        onPointerDown={(e) => e.currentTarget.setPointerCapture(e.pointerId)}
        onPointerMove={(e) => { if (e.currentTarget.hasPointerCapture(e.pointerId)) setWidth(window.innerWidth - e.clientX); }}
        onKeyDown={(e) => { if (e.key === "ArrowLeft") setWidth(width + 24); if (e.key === "ArrowRight") setWidth(width - 24); }}
        onDoubleClick={() => setWidth(420)} />
      <header className="flex h-14 shrink-0 items-center justify-between border-b px-4">
        <div className="flex items-center gap-2 font-semibold"><Bot className="h-5 w-5 text-primary" aria-hidden /> HR Assistant Agent</div>
        <Button variant="ghost" size="icon" aria-label="Close HR Assistant Agent" onClick={onClose}><X className="h-4 w-4" /></Button>
      </header>
      <div className="flex-1 space-y-3 overflow-y-auto p-4" aria-live="polite">
        {messages.length === 0 && (
          <div className="space-y-2 text-sm text-muted-foreground">
            <p>Hi! I can look things up and prepare actions for you. Anything that changes data asks for your confirmation first. I can never approve leave: managers do that on the Leave page.</p>
            <div className="flex flex-wrap gap-2">
              {SUGGESTIONS.map((s) => <Button key={s} size="sm" variant="outline" onClick={() => send(s)}>{s}</Button>)}
            </div>
          </div>
        )}
        {messages.map((m) => <Bubble key={m.id} msg={m} onDecide={(approve) => m.proposal && decide(m.id, m.proposal.token, approve)} />)}
        {busy && <div role="status" className="flex items-center gap-2 text-xs text-muted-foreground"><Loader2 className="h-3 w-3 animate-spin" aria-hidden /> Thinking…</div>}
        <div ref={bottom} />
      </div>
      <form className="flex gap-2 border-t p-3" onSubmit={(e) => { e.preventDefault(); void send(input); }}>
        <input aria-label="Message" value={input} onChange={(e) => setInput(e.target.value)} maxLength={4000} placeholder="Ask about leave, tickets, meetings…"
          className="min-w-0 flex-1 rounded-md border bg-card px-3 py-2 text-sm focus-visible:outline-2 focus-visible:outline-primary" />
        <Button type="submit" size="icon" aria-label="Send" disabled={busy || !input.trim()}><Send className="h-4 w-4" /></Button>
      </form>
    </aside>
  );
}
