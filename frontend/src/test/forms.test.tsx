import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";
import { describe, expect, it, vi } from "vitest";
import { leaveSchema } from "@/pages/Leave";
import { loginSchema } from "@/pages/Login";
import { ticketSchema } from "@/pages/Tickets";
import { onboardSchema } from "@/pages/Workflows";
import { meetingSchema } from "@/pages/Meetings";
import Login from "@/pages/Login";
import { AuthProvider } from "@/lib/auth";

describe("zod schemas", () => {
  const ok = { leave_type: "casual", start_date: "2026-03-02", end_date: "2026-03-03", half_day: "", reason: "" } as const;
  it("accepts a valid leave request", () => expect(leaveSchema.safeParse(ok).success).toBe(true));
  it("rejects an end date before the start", () => {
    const r = leaveSchema.safeParse({ ...ok, end_date: "2026-03-01" });
    expect(r.success).toBe(false);
  });
  it("rejects a half day across several dates", () => expect(leaveSchema.safeParse({ ...ok, half_day: "first_half" }).success).toBe(false));
  it("validates login, ticket, onboarding and meeting forms", () => {
    expect(loginSchema.safeParse({ login: " ", password: "x" }).success).toBe(false);
    expect(ticketSchema.safeParse({ item: "Laptop", reason: "", priority: "low" }).success).toBe(false);
    expect(onboardSchema.safeParse({ name: "A", email: "not-an-email", title: "", department: "" }).success).toBe(false);
    expect(onboardSchema.safeParse({ name: "A", email: "", title: "", department: "" }).success).toBe(true);
    expect(meetingSchema.safeParse({ topic: "Sync", meeting_dt: "2026-03-02T10:00", duration_minutes: "30" }).success).toBe(true);
    expect(meetingSchema.safeParse({ topic: "Sync", meeting_dt: "2026-03-02T10:00", duration_minutes: "1" }).success).toBe(false);
  });
});

describe("Login page", () => {
  it("shows validation errors and does not call the API when empty", async () => {
    const fetchSpy = vi.spyOn(globalThis, "fetch");
    render(<MemoryRouter><AuthProvider><Login /></AuthProvider></MemoryRouter>);
    await userEvent.click(screen.getByRole("button", { name: "Sign in" }));
    await waitFor(() => expect(screen.getByText("Enter your employee ID or e-mail")).toBeInTheDocument());
    expect(fetchSpy).not.toHaveBeenCalled();
  });
  it("offers the three demo roles and the demo banner", () => {
    render(<MemoryRouter><AuthProvider><Login /></AuthProvider></MemoryRouter>);
    for (const label of ["HR Admin", "Manager", "Employee"]) expect(screen.getByRole("button", { name: label })).toBeInTheDocument();
    expect(screen.getByRole("note")).toHaveTextContent("Demo – data resets");
  });
});

describe("onboarding form rules", () => {
  const base = { name: "New Hire", email: "", title: "", department: "", manager_id: "", intro_meeting_at: "" };
  it("only accepts company e-mail addresses", () => {
    expect(onboardSchema.safeParse({ ...base, email: "x@gmail.com" }).success).toBe(false);
    expect(onboardSchema.safeParse({ ...base, email: "new.hire@atliq.com" }).success).toBe(true);
  });
  it("needs a manager for the intro meeting", () => {
    expect(onboardSchema.safeParse({ ...base, intro_meeting_at: "2026-03-02T10:00" }).success).toBe(false);
    expect(onboardSchema.safeParse({ ...base, manager_id: "E003", intro_meeting_at: "2026-03-02T10:00" }).success).toBe(true);
  });
});
