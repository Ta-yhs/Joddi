import { useState, type FormEvent } from "react";
import { Link, Navigate, useLocation, useNavigate } from "react-router-dom";
import { AlertCircle, Moon, ShieldCheck, Sun, UserCheck } from "lucide-react";
import { extractApiError } from "@/api/client";
import { Button } from "@/components/ui/Button";
import { Card, CardContent } from "@/components/ui/Card";
import { FieldLabel, Input } from "@/components/ui/Input";
import { useAuth } from "@/contexts/AuthContext";
import { useI18n } from "@/contexts/I18nContext";
import { useTheme } from "@/contexts/ThemeContext";

const ENABLE_DEMO_LOGIN =
  import.meta.env.DEV || import.meta.env.VITE_ENABLE_DEMO_LOGIN === "true";

const DEMO_CUSTOMER = {
  email: "somchai@joddi.demo",
  password: "DemoCustomer!2026",
};

const DEMO_ADMIN = {
  email: "admin@joddi.demo",
  password: "DemoAdmin!2026",
};

export function LoginPage() {
  const { user, login } = useAuth();
  const { language, toggleLanguage, ui } = useI18n();
  const { theme, toggleTheme } = useTheme();
  const navigate = useNavigate();
  const location = useLocation();

  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [submitting, setSubmitting] = useState(false);
  const [errorMessage, setErrorMessage] = useState<string | null>(null);

  if (user) {
    const dest = user.role === "ADMIN" ? "/admin" : "/";
    return <Navigate to={dest} replace />;
  }

  const fromPath = (location.state as { from?: string } | null)?.from;

  async function handleSubmit(e: FormEvent) {
    e.preventDefault();
    setErrorMessage(null);
    setSubmitting(true);
    try {
      const result = await login(email, password);
      if (result.error || !result.user) {
        const parsed = extractApiError(result.error, language);
        setErrorMessage(parsed.message);
        return;
      }
      if (result.user.role === "ADMIN") {
        navigate("/admin", { replace: true });
      } else if (fromPath && fromPath !== "/login" && fromPath !== "/register") {
        navigate(fromPath, { replace: true });
      } else {
        navigate("/", { replace: true });
      }
    } finally {
      setSubmitting(false);
    }
  }

  function fillDemo(creds: { email: string; password: string }) {
    setEmail(creds.email);
    setPassword(creds.password);
    setErrorMessage(null);
  }

  return (
    <div className="flex min-h-[calc(100dvh-2rem)] flex-col items-center justify-center bg-canvas px-4 py-8">
      <div className="mb-6 flex w-full max-w-md items-center justify-between">
        <div className="flex items-center gap-2.5">
          <div className="flex h-9 w-9 items-center justify-center rounded-xl bg-accent text-base font-extrabold text-accent-fg shadow-sm">
            J
          </div>
          <div>
            <div className="text-sm font-bold tracking-tight text-fg">Joddi Lite</div>
            <div className="text-[11px] text-muted">{ui.brand.tagline}</div>
          </div>
        </div>
        <div className="flex items-center gap-1.5">
          <button
            type="button"
            onClick={toggleLanguage}
            className="flex h-8 cursor-pointer items-center justify-center rounded-lg border border-line bg-surface px-2.5 text-xs font-semibold text-fg hover:bg-elevated"
          >
            {language === "en" ? "EN" : "TH"}
          </button>
          <button
            type="button"
            onClick={toggleTheme}
            aria-label={theme === "dark" ? ui.controls.switchToLight : ui.controls.switchToDark}
            className="flex h-8 w-8 cursor-pointer items-center justify-center rounded-lg border border-line bg-surface text-muted hover:bg-elevated hover:text-fg"
          >
            {theme === "dark" ? <Sun className="h-4 w-4" /> : <Moon className="h-4 w-4" />}
          </button>
        </div>
      </div>

      <Card className="w-full max-w-md">
        <CardContent className="p-6">
          <h1 className="text-xl font-bold tracking-tight text-fg">{ui.auth.welcomeBack}</h1>
          <p className="mt-1 text-sm text-muted">{ui.auth.signInSubtitle}</p>

          {ENABLE_DEMO_LOGIN && (
            <div className="mt-5 rounded-xl border border-line bg-elevated/70 p-3.5">
              <div className="text-xs font-semibold text-fg">{ui.auth.demoAccessTitle}</div>
              <p className="mt-0.5 text-[11px] text-muted">{ui.auth.demoHint}</p>
              <div className="mt-2.5 grid grid-cols-1 gap-2 sm:grid-cols-2">
                <Button
                  type="button"
                  variant="outline"
                  size="sm"
                  data-testid="demo-customer-btn"
                  onClick={() => fillDemo(DEMO_CUSTOMER)}
                  className="justify-start"
                >
                  <UserCheck className="h-3.5 w-3.5 text-sky-400" />
                  <span className="truncate">{ui.auth.demoCustomerBtn}</span>
                </Button>
                <Button
                  type="button"
                  variant="outline"
                  size="sm"
                  data-testid="demo-admin-btn"
                  onClick={() => fillDemo(DEMO_ADMIN)}
                  className="justify-start"
                >
                  <ShieldCheck className="h-3.5 w-3.5 text-amber-400" />
                  <span className="truncate">{ui.auth.demoAdminBtn}</span>
                </Button>
              </div>
            </div>
          )}

          {errorMessage && (
            <div
              role="alert"
              className="mt-4 flex items-start gap-2.5 rounded-xl border border-rose-500/30 bg-rose-500/10 p-3 text-xs text-rose-600 dark:text-rose-300"
            >
              <AlertCircle className="mt-0.5 h-4 w-4 shrink-0" />
              <span>{errorMessage}</span>
            </div>
          )}

          <form onSubmit={handleSubmit} className="mt-5 space-y-4">
            <div>
              <FieldLabel htmlFor="login-email">{ui.auth.email}</FieldLabel>
              <Input
                id="login-email"
                type="email"
                autoComplete="email"
                required
                value={email}
                onChange={(e) => setEmail(e.target.value)}
                placeholder="somchai@joddi.demo"
              />
            </div>

            <div>
              <div className="flex items-center justify-between">
                <FieldLabel htmlFor="login-password">{ui.auth.password}</FieldLabel>
                <Link to="/forgot-password" className="mb-1.5 text-xs font-medium text-link hover:underline">
                  {ui.auth.forgotPasswordLink}
                </Link>
              </div>
              <Input
                id="login-password"
                type="password"
                autoComplete="current-password"
                required
                value={password}
                onChange={(e) => setPassword(e.target.value)}
                placeholder="••••••••••••"
              />
            </div>

            <Button type="submit" size="lg" disabled={submitting} className="w-full">
              {submitting ? ui.auth.signingIn : ui.auth.signInButton}
            </Button>
          </form>

          <p className="mt-5 text-center text-xs text-muted">
            {ui.auth.noAccount}{" "}
            <Link to="/register" className="font-semibold text-link hover:underline">
              {ui.auth.registerButton}
            </Link>
          </p>
        </CardContent>
      </Card>
    </div>
  );
}
