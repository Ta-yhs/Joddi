import { useCallback, useEffect, useRef, useState, type FormEvent } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { AlertCircle, CheckCircle2, MailCheck } from "lucide-react";
import { apiClient, extractApiError } from "@/api/client";
import { Button } from "@/components/ui/Button";
import { Card, CardContent } from "@/components/ui/Card";
import { FieldLabel, Input } from "@/components/ui/Input";
import { useAuth } from "@/contexts/AuthContext";
import { useI18n } from "@/contexts/I18nContext";

export function VerifyEmailPage() {
  const { user, setUser } = useAuth();
  const { language, ui } = useI18n();
  const [searchParams] = useSearchParams();
  const initialToken = searchParams.get("token") ?? "";

  const [token, setToken] = useState(initialToken);
  const [resendEmail, setResendEmail] = useState(user?.email ?? "");
  const [submitting, setSubmitting] = useState(false);
  const [statusMsg, setStatusMsg] = useState<string | null>(null);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);
  const autoAttemptedRef = useRef(false);
  const verifiedEmailRef = useRef<string | null>(null);

  useEffect(() => {
    if (user?.email && !resendEmail) {
      setResendEmail(user.email);
    }
  }, [user?.email, resendEmail]);

  useEffect(() => {
    if (user && verifiedEmailRef.current === user.email && !user.email_verified) {
      setUser({
        ...user,
        email_verified: true,
        email_verified_at: new Date().toISOString(),
      });
    }
  }, [user, setUser]);

  const submitToken = useCallback(
    async (rawToken: string) => {
      if (!rawToken.trim()) return;
      setSubmitting(true);
      setErrorMsg(null);
      setStatusMsg(null);
      try {
        const { data, error } = await apiClient.POST("/api/v1/auth/verify-email", {
          body: { token: rawToken.trim() },
        });
        if (error || !data) {
          setErrorMsg(extractApiError(error, language).message);
          return;
        }
        verifiedEmailRef.current = data.email;
        setStatusMsg(ui.auth.emailVerifiedSuccess);
        if (user && user.email.toLowerCase() === data.email.toLowerCase()) {
          setUser({
            ...user,
            email_verified: true,
            email_verified_at: new Date().toISOString(),
          });
        }
      } catch (err) {
        setErrorMsg(extractApiError(err, language).message);
      } finally {
        setSubmitting(false);
      }
    },
    [language, setUser, ui.auth.emailVerifiedSuccess, user],
  );

  useEffect(() => {
    if (initialToken && !autoAttemptedRef.current) {
      autoAttemptedRef.current = true;
      void submitToken(initialToken);
    }
  }, [initialToken, submitToken]);

  async function handleSubmit(e: FormEvent) {
    e.preventDefault();
    await submitToken(token);
  }

  async function handleResend() {
    if (!resendEmail.trim() || submitting) return;
    setSubmitting(true);
    setErrorMsg(null);
    setStatusMsg(null);
    try {
      const { data, error } = await apiClient.POST("/api/v1/auth/resend-verification", {
        body: { email: resendEmail.trim() },
      });
      if (error || !data) {
        setErrorMsg(extractApiError(error, language).message);
        return;
      }
      setStatusMsg(data.message);
    } catch (err) {
      setErrorMsg(extractApiError(err, language).message);
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <div className="flex min-h-[calc(100dvh-2rem)] flex-col items-center justify-center bg-canvas px-4 py-8">
      <Card className="w-full max-w-md">
        <CardContent className="p-6">
          <div className="mb-3 flex h-10 w-10 items-center justify-center rounded-xl bg-accent/15 text-accent">
            <MailCheck className="h-5 w-5" />
          </div>
          <h1 className="text-xl font-bold tracking-tight text-fg">{ui.auth.verifyEmailTitle}</h1>
          <p className="mt-1 text-sm text-muted">{ui.auth.verifyEmailSubtitle}</p>

          {errorMsg && (
            <div
              role="alert"
              className="mt-4 flex items-start gap-2 rounded-xl border border-rose-500/30 bg-rose-500/10 p-3 text-xs text-rose-600 dark:text-rose-300"
            >
              <AlertCircle className="mt-0.5 h-4 w-4 shrink-0" />
              <span>{errorMsg}</span>
            </div>
          )}

          {statusMsg && (
            <div
              role="status"
              className="mt-4 flex items-start gap-2 rounded-xl border border-emerald-500/30 bg-emerald-500/10 p-3 text-xs text-emerald-700 dark:text-emerald-300"
            >
              <CheckCircle2 className="mt-0.5 h-4 w-4 shrink-0" />
              <span>{statusMsg}</span>
            </div>
          )}

          <form onSubmit={handleSubmit} className="mt-5 space-y-4">
            <div>
              <FieldLabel htmlFor="ve-token">{ui.auth.verifyTokenLabel}</FieldLabel>
              <Input
                id="ve-token"
                required
                value={token}
                onChange={(e) => setToken(e.target.value)}
                className="font-mono-code"
              />
            </div>
            <Button type="submit" size="lg" disabled={submitting} className="w-full">
              {submitting ? ui.auth.verifyingEmail : ui.auth.verifyEmailBtn}
            </Button>
          </form>

          <div className="mt-5 space-y-2 border-t border-line pt-4">
            <FieldLabel htmlFor="ve-resend-email">{ui.auth.email}</FieldLabel>
            <div className="flex gap-2">
              <Input
                id="ve-resend-email"
                type="email"
                value={resendEmail}
                onChange={(e) => setResendEmail(e.target.value)}
                placeholder="you@example.com"
              />
              <Button
                type="button"
                variant="secondary"
                disabled={submitting || !resendEmail.trim()}
                onClick={() => void handleResend()}
              >
                {ui.auth.resendVerificationBtn}
              </Button>
            </div>
          </div>

          <p className="mt-5 text-center text-xs text-muted">
            <Link to={user ? "/" : "/login"} className="font-semibold text-link hover:underline">
              {ui.auth.backToLogin}
            </Link>
          </p>
        </CardContent>
      </Card>
    </div>
  );
}
