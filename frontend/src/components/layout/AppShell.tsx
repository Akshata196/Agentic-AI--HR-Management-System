import { useMutation, useQueryClient } from "@tanstack/react-query";
import { Bell, CalendarDays, ClipboardCheck, GitBranch, LayoutDashboard, LogOut, Mail, Menu, MessageCircle, Moon, ScrollText, Sun, Ticket, Users, BarChart3, FlaskConical, BookOpen } from "lucide-react";
import { useState } from "react";
import { Link, NavLink, Outlet, useNavigate } from "react-router-dom";
import { ChatPanel } from "@/components/chat/ChatPanel";
import { Avatar, Badge, Button } from "@/components/ui";
import { isHR, isManagerOrHR, useAuth } from "@/lib/auth";
import { api } from "@/lib/api";
import { useNotifications } from "@/lib/queries";
import { useTheme } from "@/lib/theme";
import { cn, formatDateTime, roleLabel } from "@/lib/utils";

interface NavItem { to: string; label: string; icon: typeof Users; show: boolean }

export function DemoBanner() {
  return (
    <div role="note" className="flex items-center justify-center gap-2 bg-warning/25 px-3 py-1.5 text-center text-xs font-medium">
      <FlaskConical className="h-3.5 w-3.5" aria-hidden /> Demo – data resets. All people and data shown are fictional.
    </div>
  );
}

function NotificationBell() {
  const { data } = useNotifications();
  const qc = useQueryClient();
  const navigate = useNavigate();
  const [open, setOpen] = useState(false);
  const readAll = useMutation({ mutationFn: () => api("/api/notifications/read-all", { method: "POST" }), onSuccess: () => qc.invalidateQueries({ queryKey: ["notifications"] }) });
  const readOne = useMutation({ mutationFn: (id: number) => api(`/api/notifications/${id}/read`, { method: "POST" }), onSuccess: () => qc.invalidateQueries({ queryKey: ["notifications"] }) });
  const unread = data?.unread_count ?? 0;

  return (
    <div className="relative">
      <Button variant="ghost" size="icon" aria-label={`Notifications (${unread} unread)`} onClick={() => setOpen((o) => !o)}>
        <Bell className="h-5 w-5" />
        {unread > 0 && <span className="absolute right-1 top-1 flex h-4 min-w-4 items-center justify-center rounded-full bg-danger px-1 text-[10px] text-white">{unread}</span>}
      </Button>
      {open && (
        <div className="absolute right-0 z-40 mt-2 w-80 max-w-[90vw] rounded-xl border bg-card shadow-xl">
          <div className="flex items-center justify-between border-b px-3 py-2">
            <span className="text-sm font-semibold">Notifications</span>
            <Button size="sm" variant="ghost" disabled={unread === 0} onClick={() => readAll.mutate()}>Mark all read</Button>
          </div>
          <ul className="max-h-80 overflow-y-auto">
            {(data?.items ?? []).length === 0 && <li className="p-4 text-center text-sm text-muted-foreground">You are all caught up.</li>}
            {data?.items.map((n) => (
              <li key={n.notification_id}>
                <button className={cn("block w-full cursor-pointer border-b px-3 py-2 text-left hover:bg-muted", !n.read && "bg-primary/5")}
                  onClick={() => { if (!n.read) readOne.mutate(n.notification_id); setOpen(false); if (n.link) navigate(n.link.startsWith("/leave") ? "/leave" : n.link.startsWith("/tickets") ? "/tickets" : "/"); }}>
                  <span className="block text-sm font-medium">{n.title}</span>
                  <span className="block text-xs text-muted-foreground">{n.body}</span>
                  <span className="block text-[11px] text-muted-foreground">{formatDateTime(n.created_at)}</span>
                </button>
              </li>
            ))}
          </ul>
        </div>
      )}
    </div>
  );
}

export function AppShell() {
  const { user, logout } = useAuth();
  const { theme, toggle } = useTheme();
  const [menuOpen, setMenuOpen] = useState(false);
  const [chatOpen, setChatOpen] = useState(false);
  const hr = isHR(user);
  const mgr = isManagerOrHR(user);

  const items: NavItem[] = [
    { to: "/", label: "Dashboard", icon: LayoutDashboard, show: true },
    { to: "/employees", label: "Employees", icon: Users, show: true },
    { to: "/leave", label: "Leave", icon: ClipboardCheck, show: true },
    { to: "/meetings", label: "Meetings", icon: CalendarDays, show: true },
    { to: "/tickets", label: "Tickets", icon: Ticket, show: true },
    { to: "/workflows", label: "Workflows", icon: GitBranch, show: mgr },
    { to: "/reports", label: "Reports", icon: BarChart3, show: mgr },
    { to: "/audit", label: "Audit log", icon: ScrollText, show: hr },
    { to: "/outbox", label: "Email outbox", icon: Mail, show: hr },
    { to: "/policies", label: "Policies", icon: BookOpen, show: hr },
  ];

  return (
    <div className="flex min-h-screen flex-col">
      <DemoBanner />
      <div className="flex flex-1">
        <aside className={cn("fixed inset-y-0 left-0 z-30 w-60 shrink-0 border-r bg-card pt-8 transition-transform md:static md:translate-x-0 md:pt-0", menuOpen ? "translate-x-0" : "-translate-x-full")}>
          <Link to="/" className="flex items-center gap-2 px-5 py-4 text-lg font-semibold"><span className="flex h-8 w-8 items-center justify-center rounded-lg bg-primary text-xs text-primary-foreground">HR</span>AtliQ HR</Link>
          <nav aria-label="Main" className="space-y-1 px-3">
            {items.filter((i) => i.show).map(({ to, label, icon: Icon }) => (
              <NavLink key={to} to={to} end={to === "/"} onClick={() => setMenuOpen(false)}
                className={({ isActive }) => cn("flex items-center gap-3 rounded-md px-3 py-2 text-sm font-medium", isActive ? "bg-primary/15 text-primary" : "text-muted-foreground hover:bg-muted hover:text-foreground")}>
                <Icon className="h-4 w-4" aria-hidden />{label}
              </NavLink>
            ))}
          </nav>
        </aside>
        {menuOpen && <div className="fixed inset-0 z-20 bg-black/40 md:hidden" onClick={() => setMenuOpen(false)} />}

        <div className="flex min-w-0 flex-1 flex-col">
          <header className="flex h-14 items-center justify-between border-b bg-card px-4">
            <Button variant="ghost" size="icon" className="md:hidden" aria-label="Open menu" onClick={() => setMenuOpen(true)}><Menu className="h-5 w-5" /></Button>
            <div className="hidden md:block" />
            <div className="flex items-center gap-1">
              <Button variant={chatOpen ? "default" : "outline"} size="sm" className="mr-1" aria-pressed={chatOpen} onClick={() => setChatOpen((o) => !o)}>
                <MessageCircle className="h-4 w-4" aria-hidden /> HR Assistant Agent
              </Button>
              <Button variant="ghost" size="icon" aria-label="Toggle dark mode" onClick={toggle}>{theme === "dark" ? <Sun className="h-5 w-5" /> : <Moon className="h-5 w-5" />}</Button>
              <NotificationBell />
              <div className="ml-2 flex items-center gap-2">
                <Avatar name={user?.name ?? "?"} />
                <div className="hidden text-sm leading-tight sm:block">
                  <div className="font-medium">{user?.name}</div>
                  <Badge tone="info">{roleLabel(user?.role)}</Badge>
                </div>
                <Button variant="ghost" size="icon" aria-label="Log out" onClick={logout}><LogOut className="h-4 w-4" /></Button>
              </div>
            </div>
          </header>
          <main className="flex-1 p-4 md:p-8"><Outlet /></main>
        </div>
        <ChatPanel open={chatOpen} onClose={() => setChatOpen(false)} />
      </div>
    </div>
  );
}
