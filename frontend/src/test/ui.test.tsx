import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";
import { describe, expect, it, vi } from "vitest";
import { DataTable } from "@/components/ui/DataTable";
import { EmptyState, ErrorState, QueryBoundary, statusTone } from "@/components/ui";
import { OrgChart } from "@/pages/Employees";
import { TicketCard } from "@/pages/Tickets";
import { errorMessage } from "@/lib/api";
import { cn, initials, isoDate } from "@/lib/utils";
import type { Employee, Ticket } from "@/lib/types";

describe("utils", () => {
  it("merges classes with later ones winning", () => expect(cn("p-2", "p-4")).toBe("p-4"));
  it("builds initials", () => expect(initials("Asha Rao")).toBe("AR"));
  it("formats local ISO dates", () => expect(isoDate(new Date(2026, 0, 5))).toBe("2026-01-05"));
  it("reads FastAPI error shapes", () => {
    expect(errorMessage("Nope", "x")).toBe("Nope");
    expect(errorMessage([{ msg: "bad date" }, { msg: "bad name" }], "x")).toBe("bad date; bad name");
    expect(errorMessage(undefined, "fallback")).toBe("fallback");
  });
  it("colours statuses", () => {
    expect(statusTone("approved")).toBe("success");
    expect(statusTone("denied")).toBe("danger");
    expect(statusTone("In Progress")).toBe("warning");
  });
});

describe("DataTable", () => {
  const rows = [{ n: "b" }, { n: "c" }, { n: "a" }];
  it("sorts when a header is clicked, and reverses on a second click", async () => {
    render(<DataTable rows={rows} rowKey={(r) => r.n} columns={[{ key: "n", header: "Name", sortValue: (r) => r.n }]} />);
    const names = () => screen.getAllByRole("row").slice(1).map((r) => within(r).getByRole("cell").textContent);
    expect(names()).toEqual(["b", "c", "a"]);
    await userEvent.click(screen.getByRole("button", { name: /name/i }));
    expect(names()).toEqual(["a", "b", "c"]);
    await userEvent.click(screen.getByRole("button", { name: /name/i }));
    expect(names()).toEqual(["c", "b", "a"]);
  });
});

describe("states", () => {
  it("shows an empty state", () => {
    render(<EmptyState title="Nothing here" hint="Add one" />);
    expect(screen.getByText("Nothing here")).toBeInTheDocument();
  });
  it("shows an error with a retry button", async () => {
    const retry = vi.fn();
    render(<ErrorState error={new Error("Boom")} onRetry={retry} />);
    expect(screen.getByRole("alert")).toHaveTextContent("Boom");
    await userEvent.click(screen.getByRole("button", { name: /try again/i }));
    expect(retry).toHaveBeenCalled();
  });
  it("QueryBoundary handles loading, error, empty and data", () => {
    const base = { isError: false, error: null, refetch: vi.fn() };
    const { rerender } = render(<QueryBoundary query={{ ...base, isLoading: true, data: undefined }}>{() => <p>data</p>}</QueryBoundary>);
    expect(screen.getByRole("status")).toBeInTheDocument();
    rerender(<QueryBoundary query={{ ...base, isLoading: false, data: [] as string[] }} isEmpty={(d) => d.length === 0} empty={<p>empty</p>}>{() => <p>data</p>}</QueryBoundary>);
    expect(screen.getByText("empty")).toBeInTheDocument();
    rerender(<QueryBoundary query={{ ...base, isLoading: false, data: ["x"] }}>{(d) => <p>data {d[0]}</p>}</QueryBoundary>);
    expect(screen.getByText("data x")).toBeInTheDocument();
    rerender(<QueryBoundary query={{ ...base, isLoading: false, isError: true, error: new Error("down"), data: undefined }}>{() => <p>data</p>}</QueryBoundary>);
    expect(screen.getByRole("alert")).toHaveTextContent("down");
  });
});

const emp = (id: string, name: string, manager: string | null): Employee => ({ emp_id: id, name, manager_id: manager, email: null, role: "Employee", title: null, department: null, location: null, status: "active", timezone: "UTC", hired_date: null });

describe("OrgChart", () => {
  it("nests reports under their manager", () => {
    render(<MemoryRouter><OrgChart employees={[emp("E1", "Boss One", null), emp("E2", "Report Two", "E1")]} /></MemoryRouter>);
    const boss = screen.getByText("Boss One").closest("li")!;
    expect(within(boss).getByText("Report Two")).toBeInTheDocument();
  });
});

describe("TicketCard", () => {
  const ticket: Ticket = { ticket_id: "T0001", emp_id: "E4", item: "Laptop", reason: "Old one broke", status: "Open", priority: "urgent", assignee_id: null, due_at: null, sla_state: "breached", created_at: "", updated_at: "" };
  it("shows priority and SLA badges and lets HR move it", async () => {
    const onMove = vi.fn();
    render(<TicketCard t={ticket} canMove owner="Dev Four" onMove={onMove} />);
    expect(screen.getByText("urgent")).toBeInTheDocument();
    expect(screen.getByText("Overdue")).toBeInTheDocument();
    await userEvent.selectOptions(screen.getByLabelText("Move T0001"), "In Progress");
    expect(onMove).toHaveBeenCalledWith("In Progress");
  });
  it("hides the status control for non-HR users", () => {
    render(<TicketCard t={ticket} canMove={false} owner="Dev Four" onMove={vi.fn()} />);
    expect(screen.queryByLabelText("Move T0001")).toBeNull();
  });
});

import { isHR, isManagerOrHR } from "@/lib/auth";
import { roleLabel } from "@/lib/utils";
import type { User } from "@/lib/types";

describe("roles", () => {
  const u = (role: string): User => ({ emp_id: "E1", name: "A", email: null, role, title: null, department: null });
  it("uses the API role codes", () => {
    expect(isHR(u("hr_admin"))).toBe(true);
    expect(isHR(u("manager"))).toBe(false);
    expect(isManagerOrHR(u("manager"))).toBe(true);
    expect(isManagerOrHR(u("employee"))).toBe(false);
    expect(roleLabel("hr_admin")).toBe("HR Admin");
  });
});
