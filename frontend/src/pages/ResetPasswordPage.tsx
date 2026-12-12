import { useState, type FormEvent } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { AlertCircle, CheckCircle2, KeyRound } from "lucide-react";
import { apiClient, extractApiError } from "@/api/client";
import { Button } from "@/components/ui/Button";
import { Card, CardContent } from "@/components/ui/Card";
import { FieldLabel, Input } from "@/components/ui/Input";
import { useI18n } from "@/contexts/I18nContext";

export function ResetPasswordPage() {
  const { language, ui } = useI18n();
  const [searchParams] = useSearchParams();
  const [token, setToken] = useState(searchParams.get("token") ?? "");
  const [newPassword, setNewPassword] = useState("");
  const [submitting, setSubmitting] = useState(false);
  const [doneMessage, setDoneMessage] = useState<string | null>(null);
  const [errorMessage, setErrorMessage] = useState<string | null>(null);

  async function handleSubmit(e: FormEvent) {
    e.preventDefault();
    if (!token.trim() || submitting) return;
    if (newPassword.length < 12) {
      setErrorMessage(ui.auth.passwordHint);
      return;
    }
    setSubmitting(true);
    setErrorMessage(null);
    setDoneMessage(null);
    try {
      const { data, error } = await apiClient.POST("/api/v1/auth/reset-password", {
        body: { token: token.trim(), new_password: newPassword },
      });
      if (error || !data) {
        setErrorMessage(extractApiError(error, language).message);
        return;
      }
      setDoneMessage(data.message);
      setNewPassword("");
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <div className="flex min-h-[calc(100dvh-2rem)] flex-col items-center justify-center bg-canvas px-4 py-8">
      <Card className="w-full max-w-md">
        <CardContent className="p-6">
          <div className="mb-3 flex h-10 w-10 items-center justify-center rounded-xl bg-accent/15 text-accent">
            <KeyRound className="h-5 w-5" />
          </div>
          <h1 className="text-xl font-bold tracking-tight text-fg">
            {ui.auth.resetPasswordTitle}
          </h1>
          <p className="mt-1 text-sm text-muted">{ui.auth.resetPasswordSubtitle}</p>

          {errorMessage && (
            <div
              role="alert"
              className="mt-4 flex items-start gap-2 rounded-xl border border-rose-500/30 bg-rose-500/10 p-3 text-xs text-rose-600 dark:text-rose-300"
            >
              <AlertCircle className="mt-0.5 h-4 w-4 shrink-0" />
              <span>{errorMessage}</span>
            </div>
          )}

          {doneMessage && (
            <div
              role="status"
              className="mt-4 flex items-start gap-2 rounded-xl border border-emerald-500/30 bg-emerald-500/10 p-3 text-xs text-emerald-700 dark:text-emerald-300"
            >
              <CheckCircle2 className="mt-0.5 h-4 w-4 shrink-0" />
              <span>{doneMessage}</span>
            </div>
          )}

          <form onSubmit={handleSubmit} className="mt-5 space-y-4">
            <div>
              <FieldLabel htmlFor="rp-token">{ui.auth.resetTokenLabel}</FieldLabel>
              <Input
                id="rp-token"
                required
                value={token}
                onChange={(e) => setToken(e.target.value)}
                className="font-mono-code"
              />
            </div>
            <div>
              <FieldLabel htmlFor="rp-pw">{ui.auth.newPasswordLabel}</FieldLabel>
              <Input
                id="rp-pw"
                type="password"
                required
                minLength={12}
                value={newPassword}
                onChange={(e) => setNewPassword(e.target.value)}
                placeholder="••••••••••••"
              />
              <p className="mt-1 text-[11px] text-muted">{ui.auth.passwordHint}</p>
            </div>
            <Button type="submit" size="lg" disabled={submitting} className="w-full">
              {submitting ? ui.auth.resettingPassword : ui.auth.resetPasswordBtn}
            </Button>
          </form>

          <p className="mt-5 text-center text-xs text-muted">
            <Link to="/login" className="font-semibold text-link hover:underline">
              {ui.auth.backToLogin}
            </Link>
          </p>
        </CardContent>
      </Card>
    </div>
  );
}
