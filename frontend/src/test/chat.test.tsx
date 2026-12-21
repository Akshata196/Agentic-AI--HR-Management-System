import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import { applyEvent, ConfirmCard, SourceChips, ToolTimeline, type ChatMessage } from "@/components/chat/ChatPanel";
import { parseSse, type ChatEvent } from "@/lib/api";

const base: ChatMessage = { id: 1, role: "assistant", content: "", steps: [] };

describe("chat events", () => {
  it("parses complete SSE events and keeps the partial rest", () => {
    const { events, rest } = parseSse('event: message\ndata: {"type":"message","content":"hi"}\n\nevent: done\ndata: {"ty');
    expect(events).toEqual([{ type: "message", content: "hi" }]);
    expect(rest).toContain("event: done");
  });

  it("builds a tool timeline, a confirmation and the final text", () => {
    const seq: ChatEvent[] = [
      { type: "tool_call", id: "a", name: "get_leave_balance", args: {}, step: 1 },
      { type: "tool_result", id: "a", name: "get_leave_balance", ok: true, summary: "{}" },
      { type: "confirmation_required", token: "t", tool: "create_ticket", summary: "Create a ticket", args: {}, expires_in: 600 },
      { type: "message", content: "Please confirm" },
    ];
    const msg = seq.reduce(applyEvent, base);
    expect(msg.steps).toEqual([{ id: "a", name: "get_leave_balance", args: {}, ok: true, summary: "{}" }]);
    expect(msg.proposal?.state).toBe("open");
    expect(msg.content).toBe("Please confirm");
  });

  it("shows errors as error messages", () => {
    const msg = applyEvent(base, { type: "error", code: "llm_rate_limited", message: "Quota used up" });
    expect(msg).toMatchObject({ content: "Quota used up", error: true });
  });
});

describe("chat components", () => {
  it("renders the tool timeline", () => {
    render(<ToolTimeline steps={[{ id: "1", name: "list_tickets", args: {}, ok: false, summary: "boom" }]} />);
    expect(screen.getByText("list tickets")).toBeInTheDocument();
    expect(screen.getByLabelText("failed")).toBeInTheDocument();
  });

  it("confirm card has Confirm and Cancel buttons that report the choice", async () => {
    const onDecide = vi.fn();
    render(<ConfirmCard proposal={{ token: "t", tool: "x", summary: "Create a ticket", state: "open" }} onDecide={onDecide} />);
    await userEvent.click(screen.getByRole("button", { name: "Confirm" }));
    await userEvent.click(screen.getByRole("button", { name: "Cancel" }));
    expect(onDecide.mock.calls).toEqual([[true], [false]]);
  });

  it("hides the buttons once the action is decided", () => {
    render(<ConfirmCard proposal={{ token: "t", tool: "x", summary: "Create a ticket", state: "done", note: "Ticket T0001 created" }} onDecide={vi.fn()} />);
    expect(screen.queryByRole("button", { name: "Confirm" })).toBeNull();
    expect(screen.getByText(/Ticket T0001 created/)).toBeInTheDocument();
  });
});

describe("policy sources", () => {
  const source = { ref: 1, policy: "wfh-policy", title: "Work From Home Policy", section: "Hybrid schedule", text: "Up to 2 days.", score: 0.8 };

  it("collects sources from tool results without duplicates", () => {
    const first = applyEvent(base, { type: "tool_result", id: "a", name: "ask_policy", ok: true, summary: "Up to 2 days [1]", sources: [source] });
    const again = applyEvent(first, { type: "tool_result", id: "b", name: "ask_policy", ok: true, summary: "x", sources: [source] });
    expect(again.sources).toEqual([source]);
  });

  it("renders source chips as plain text with the passage as tooltip", () => {
    render(<SourceChips sources={[{ ...source, text: "<img src=x onerror=alert(1)>" }]} />);
    const chip = screen.getByText(/Work From Home Policy · Hybrid schedule/);
    expect(chip).toHaveAttribute("title", "<img src=x onerror=alert(1)>");
    expect(document.querySelector("img")).toBeNull();
  });
});
