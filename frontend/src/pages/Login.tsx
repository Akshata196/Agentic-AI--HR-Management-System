import { zodResolver } from "@hookform/resolvers/zod";
import { Crown, ShieldCheck, User, UserCog } from "lucide-react";
import { useState } from "react";
import { useForm } from "react-hook-form";
import { Navigate, useNavigate } from "react-router-dom";
import { toast } from "sonner";
import { z } from "zod";
import { Button, Card, Field, Input } from "@/components/ui";
import { DemoBanner } from "@/components/layout/AppShell";
import { useAuth } from "@/lib/auth";

export const loginSchema = z.object({
  login: z.string().trim().min(1, "Enter your employee ID or e-mail"),
  password: z.string().min(1, "Enter your password"),
});
type LoginForm = z.infer<typeof loginSchema>;

const DEMO = [
  { id: "E001", label: "HR Admin", icon: ShieldCheck, password: import.meta.env.VITE_DEMO_PASSWORD_HR ?? "" },
  { id: "E003", label: "Manager", icon: UserCog, password: import.meta.env.VITE_DEMO_PASSWORD_MANAGER ?? "" },
  { id: "E100", label: "CEO", icon: Crown, password: import.meta.env.VITE_DEMO_PASSWORD_CEO ?? "" },
  { id: "E004", label: "Employee", icon: User, password: import.meta.env.VITE_DEMO_PASSWORD_EMPLOYEE ?? "" },
];

export default function Login() {
  const { user, login } = useAuth();
  const navigate = useNavigate();
  const [busy, setBusy] = useState(false);
  const form = useForm<LoginForm>({ resolver: zodResolver(loginSchema), defaultValues: { login: "", password: "" } });

  if (user) return <Navigate to="/" replace />;

  async function submit(values: LoginForm) {
    setBusy(true);
    try {
      await login(values.login, values.password);
      navigate("/", { replace: true });
    } catch (e) {
      toast.error(e instanceof Error ? e.message : "Login failed");
    } finally {
      setBusy(false);
    }
  }

  function demo(d: (typeof DEMO)[number]) {
    form.setValue("login", d.id);
    form.setValue("password", d.password);
    if (d.password) void submit({ login: d.id, password: d.password });
    else toast.info(`Enter the demo password for ${d.label} (set VITE_DEMO_PASSWORD_* to skip this step).`);
  }

  return (
    <div className="flex min-h-screen flex-col">
      <DemoBanner />
      <div className="flex flex-1 items-center justify-center p-4">
        <Card className="w-full max-w-md space-y-6 p-8">
          <div className="text-center">
            <div className="mx-auto mb-3 flex h-12 w-12 items-center justify-center rounded-xl bg-primary text-lg font-bold text-primary-foreground">HR</div>
            <h1 className="text-2xl font-semibold">AtliQ HR Assist</h1>
            <p className="text-sm text-muted-foreground">Sign in to continue</p>
          </div>
          <form onSubmit={form.handleSubmit(submit)} className="space-y-4" noValidate>
            <Field label="Employee ID or e-mail" error={form.formState.errors.login?.message}>
              <Input autoComplete="username" {...form.register("login")} />
            </Field>
            <Field label="Password" error={form.formState.errors.password?.message}>
              <Input type="password" autoComplete="current-password" {...form.register("password")} />
            </Field>
            <Button type="submit" className="w-full" loading={busy}>Sign in</Button>
          </form>
          <div>
            <p className="mb-2 text-center text-xs uppercase tracking-wide text-muted-foreground">Or try a demo role</p>
            <div className="grid grid-cols-2 gap-2 sm:grid-cols-4">
              {DEMO.map((d) => (
                <Button key={d.id} variant="outline" disabled={busy} onClick={() => demo(d)} className="h-auto flex-col py-3">
                  <d.icon className="h-5 w-5" aria-hidden />{d.label}
                </Button>
              ))}
            </div>
          </div>
        </Card>
      </div>
    </div>
  );
}
