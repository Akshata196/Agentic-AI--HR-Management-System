export type Role = "employee" | "manager" | "hr_admin" | string;

export interface User {
  emp_id: string;
  name: string;
  email: string | null;
  role: Role;
  title: string | null;
  department: string | null;
}

export interface Employee {
  emp_id: string;
  name: string;
  manager_id: string | null;
  email: string | null;
  role: Role;
  title: string | null;
  department: string | null;
  location: string | null;
  status: string;
  timezone: string;
  hired_date: string | null;
}

export interface Balance { emp_id: string; balance: number; balances: Record<string, number> }

export interface LeaveRequest {
  request_id: number;
  emp_id: string;
  start_date: string;
  end_date: string;
  days_requested: number;
  reason: string;
  status: string;
  leave_type: string;
  half_day: string | null;
  escalated: boolean;
  coverage_warnings?: string[];
}

export interface Notification {
  notification_id: number;
  kind: string;
  title: string;
  body: string;
  link: string | null;
  read: boolean;
  created_at: string | null;
}

export interface Ticket {
  ticket_id: string;
  emp_id: string;
  item: string;
  reason: string;
  status: string;
  priority: string;
  assignee_id: string | null;
  due_at: string | null;
  sla_state: string;
  created_at: string;
  updated_at: string;
}

export interface Meeting { meeting_id: number; date: string; topic: string; duration_minutes: number; attendees: string[] }
export interface Slot { start_utc: string; end_utc: string; start_local: string }

export interface WorkflowStep {
  seq: number; name: string; status: string; attempts: number; last_error: string | null;
  result: Record<string, unknown>; started_at: string | null; finished_at: string | null;
}
export interface WorkflowRun {
  run_id: number; kind: string; subject_emp_id: string | null; status: string; started_by: string | null;
  error: string | null; created_at: string | null; finished_at: string | null; steps?: WorkflowStep[];
}

export interface AuditEntry {
  audit_id: number; action: string; actor_id: string | null; entity_type: string; entity_id: string;
  outcome: string; timestamp: string | null; details: Record<string, unknown>;
}

export interface OutboxEntry {
  id: number; to_emails: string[]; subject: string; body: string; html: boolean; mode: string; status: string;
  attempts: number; last_error: string | null; created_by: string | null; created_at: string | null; sent_at: string | null;
}

export interface Headcount { total: number; departments: { department: string; headcount: number }[] }
export interface LeaveUtilisation {
  year: number; employees: number;
  by_type: { leave_type: string; used_days: number; entitled_days: number; utilisation_pct: number }[];
  by_department: { department: string; used_days: number }[];
}
export interface TicketSla {
  summary: { total: number; open: number; closed: number; breached_open: number; met: number; missed: number; sla_compliance_pct: number; avg_resolution_hours: number | null };
  by_priority: { priority: string; total: number; met: number; missed: number; breached_open: number }[];
}
export interface Department { name: string; headcount?: number; [k: string]: unknown }
export interface Holiday { holiday_date: string; name: string }
