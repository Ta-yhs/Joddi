import { useState, type FormEvent } from "react";
import { Link, Navigate, useNavigate } from "react-router-dom";
import { AlertCircle, Moon, Sun } from "lucide-react";
import type { SupportedLanguage } from "@joddi/shared";
import { extractApiError } from "@/api/client";
import { Button } from "@/components/ui/Button";
import { Card, CardContent } from "@/components/ui/Card";
import { FieldLabel, Input, Select } from "@/components/ui/Input";
import { useAuth } from "@/contexts/AuthContext";
import { useI18n } from "@/contexts/I18nContext";
import { useTheme } from "@/contexts/ThemeContext";

const TIMEZONE_OPTIONS = [
  "Asia/Vientiane",
  "Asia/Bangkok",
  "Asia/Singapore",
  "UTC",
];

export function RegisterPage() {
  const { user, register } = useAuth();
  const { language, toggleLanguage, ui } = useI18n();
  const { theme, toggleTheme } = useTheme();
  const navigate = useNavigate();

  const [displayName, setDisplayName] = useState("");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [preferredLanguage, setPreferredLanguage] = useState<SupportedLanguage>(language);
  const [timezone, setTimezone] = useState("Asia/Vientiane");
  const [submitting, setSubmitting] = useState(false);
  const [errorMessage, setErrorMessage] = useState<string | null>(null);

  if (user) {
    return <Navigate to={user.role === "ADMIN" ? "/admin" : "/"} replace />;
  }

  async function handleSubmit(e: FormEvent) {
    e.preventDefault();
    setErrorMessage(null);
    if (password.length < 12) {
      setErrorMessage(ui.auth.passwordHint);
      return;
    }

    setSubmitting(true);
    try {
      const result = await register({
        email: email.trim(),
        password,
        display_name: displayName.trim(),
        preferred_language: preferredLanguage,
        timezone,
      });
      if (result.error) {
        setErrorMessage(extractApiError(result.error, language).message);
        return;
      }
      navigate("/", { replace: true });
    } finally {
      setSubmitting(false);
    }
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
          <h1 className="text-xl font-bold tracking-tight text-fg">{ui.auth.createAccountTitle}</h1>
          <p className="mt-1 text-sm text-muted">{ui.auth.createAccountSubtitle}</p>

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
              <FieldLabel htmlFor="reg-name">{ui.auth.displayName}</FieldLabel>
              <Input
                id="reg-name"
                type="text"
                required
                maxLength={100}
                value={displayName}
                onChange={(e) => setDisplayName(e.target.value)}
                placeholder="Ananda Vong"
              />
            </div>

            <div>
              <FieldLabel htmlFor="reg-email">{ui.auth.email}</FieldLabel>
              <Input
                id="reg-email"
                type="email"
                autoComplete="email"
                required
                value={email}
                onChange={(e) => setEmail(e.target.value)}
                placeholder="you@example.com"
              />
            </div>

            <div>
              <FieldLabel htmlFor="reg-password">{ui.auth.password}</FieldLabel>
              <Input
                id="reg-password"
                type="password"
                autoComplete="new-password"
                required
                minLength={12}
                value={password}
                onChange={(e) => setPassword(e.target.value)}
                placeholder="••••••••••••"
              />
              <p className="mt-1 text-[11px] text-muted">{ui.auth.passwordHint}</p>
            </div>

            <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
              <div>
                <FieldLabel htmlFor="reg-lang">{ui.auth.preferredLanguage}</FieldLabel>
                <Select
                  id="reg-lang"
                  value={preferredLanguage}
                  onChange={(e) => setPreferredLanguage(e.target.value as SupportedLanguage)}
                >
                  <option value="en">English (EN)</option>
                  <option value="th">ภาษาไทย (TH)</option>
                </Select>
              </div>
              <div>
                <FieldLabel htmlFor="reg-tz">{ui.auth.timezone}</FieldLabel>
                <Select
                  id="reg-tz"
                  value={timezone}
                  onChange={(e) => setTimezone(e.target.value)}
                >
                  {TIMEZONE_OPTIONS.map((tz) => (
                    <option key={tz} value={tz}>
                      {tz}
                    </option>
                  ))}
                </Select>
              </div>
            </div>

            <Button type="submit" size="lg" disabled={submitting} className="w-full">
              {submitting ? ui.auth.registering : ui.auth.registerButton}
            </Button>
          </form>

          <p className="mt-5 text-center text-xs text-muted">
            {ui.auth.haveAccount}{" "}
            <Link to="/login" className="font-semibold text-link hover:underline">
              {ui.auth.signInButton}
            </Link>
          </p>
        </CardContent>
      </Card>
    </div>
  );
}
