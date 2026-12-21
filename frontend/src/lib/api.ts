/** Tiny fetch wrapper: adds the bearer token and turns API errors into readable messages. */
const BASE = (import.meta.env.VITE_API_URL ?? "http://localhost:8000").replace(/\/$/, "");
const TOKEN_KEY = "hr_token";

export const tokenStore = {
  get: (): string | null => localStorage.getItem(TOKEN_KEY),
  set: (t: string) => localStorage.setItem(TOKEN_KEY, t),
  clear: () => localStorage.removeItem(TOKEN_KEY),
};

export class ApiError extends Error {
  constructor(message: string, public status: number) {
    super(message);
  }
}

type Listener = () => void;
let onUnauthorized: Listener = () => {};
export function setUnauthorizedHandler(fn: Listener) { onUnauthorized = fn; }

/** Turn FastAPI's `detail` (string, or a list of validation errors) into one message. */
export function errorMessage(detail: unknown, fallback: string): string {
  if (typeof detail === "string") return detail;
  if (Array.isArray(detail)) {
    return detail.map((d) => (typeof d === "object" && d && "msg" in d ? String((d as { msg: unknown }).msg) : String(d))).join("; ");
  }
  return fallback;
}

export async function api<T>(path: string, options: { method?: string; body?: unknown; params?: Record<string, string | number | undefined | null>; idempotent?: boolean } = {}): Promise<T> {
  const url = new URL(BASE + path);
  for (const [k, v] of Object.entries(options.params ?? {})) {
    if (v !== undefined && v !== null && v !== "") url.searchParams.set(k, String(v));
  }
  const headers: Record<string, string> = {};
  const token = tokenStore.get();
  if (token) headers.Authorization = `Bearer ${token}`;
  if (options.body !== undefined) headers["Content-Type"] = "application/json";
  if (options.idempotent) headers["Idempotency-Key"] = crypto.randomUUID();

  let res: Response;
  try {
    res = await fetch(url, { method: options.method ?? "GET", headers, body: options.body === undefined ? undefined : JSON.stringify(options.body) });
  } catch {
    throw new ApiError("Cannot reach the server. Is the backend running?", 0);
  }
  if (res.status === 401 && token) onUnauthorized();
  const text = await res.text();
  const data = text ? JSON.parse(text) : null;
  if (!res.ok) {
    throw new ApiError(errorMessage(data?.detail, res.status === 429 ? "Too many requests. Please wait a moment." : `Request failed (${res.status})`), res.status);
  }
  return data as T;
}

/** A policy passage the Policy agent cited (`ref` is the [n] used in the answer). */
export interface PolicySource { ref: number; policy: string; title: string; section: string; text: string; score: number }

/** One event streamed by `POST /api/chat` (server-sent events). */
export type ChatEvent =
  | { type: "tool_call"; id: string; name: string; args: Record<string, unknown>; step: number }
  | { type: "tool_result"; id: string; name: string; ok: boolean; summary: string; sources?: PolicySource[] }
  | { type: "confirmation_required"; token: string; tool: string; summary: string; args: Record<string, unknown>; expires_in: number }
  | { type: "message"; content: string }
  | { type: "error"; code: string; message: string }
  | { type: "done"; steps: number };

/** Split a chunk of SSE text into complete events; returns the leftover partial text. */
export function parseSse(buffer: string): { events: ChatEvent[]; rest: string } {
  const blocks = buffer.split("\n\n");
  const rest = blocks.pop() ?? "";
  const events: ChatEvent[] = [];
  for (const block of blocks) {
    const data = block.split("\n").find((l) => l.startsWith("data: "));
    if (!data) continue;
    try { events.push(JSON.parse(data.slice(6)) as ChatEvent); } catch { /* ignore a broken event */ }
  }
  return { events, rest };
}

/** Send the conversation and call `onEvent` for each streamed event. */
export async function streamChat(messages: { role: "user" | "assistant"; content: string }[], onEvent: (e: ChatEvent) => void, signal?: AbortSignal): Promise<void> {
  const token = tokenStore.get();
  let res: Response;
  try {
    res = await fetch(BASE + "/api/chat", {
      method: "POST",
      headers: { "Content-Type": "application/json", ...(token ? { Authorization: `Bearer ${token}` } : {}) },
      body: JSON.stringify({ messages }),
      signal,
    });
  } catch {
    throw new ApiError("Cannot reach the server. Is the backend running?", 0);
  }
  if (res.status === 401 && token) onUnauthorized();
  if (!res.ok || !res.body) {
    const data = await res.json().catch(() => null);
    throw new ApiError(errorMessage(data?.detail, res.status === 429 ? "Too many requests. Please wait a moment." : `Request failed (${res.status})`), res.status);
  }
  const reader = res.body.getReader();
  const decoder = new TextDecoder();
  let buffer = "";
  for (;;) {
    const { done, value } = await reader.read();
    if (done) break;
    buffer += decoder.decode(value, { stream: true }).replace(/\r\n/g, "\n");
    const parsed = parseSse(buffer);
    buffer = parsed.rest;
    parsed.events.forEach(onEvent);
  }
}
