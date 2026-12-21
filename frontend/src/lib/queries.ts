import { useQuery } from "@tanstack/react-query";
import { api } from "./api";
import type { Employee, Notification } from "./types";

export const useEmployees = () => useQuery({ queryKey: ["employees"], queryFn: () => api<Employee[]>("/api/employees"), staleTime: 60_000 });

export const useNotifications = () =>
  useQuery({
    queryKey: ["notifications"],
    queryFn: () => api<{ unread_count: number; items: Notification[] }>("/api/notifications"),
    refetchInterval: 30_000,
  });

export function nameOf(employees: Employee[] | undefined, id: string | null | undefined): string {
  if (!id) return "–";
  return employees?.find((e) => e.emp_id === id)?.name ?? id;
}
