import { useState, type FormEvent } from "react";
import { Link, useNavigate } from "react-router-dom";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { AlertCircle, Check, Eye, EyeOff, KeyRound, LogOut, Moon, ShieldCheck, Sun } from "lucide-react";
import { formatDateOnly, type SupportedLanguage } from "@joddi/shared";
import { apiClient, extractApiError } from "@/api/client";
import { Badge } from "@/components/ui/Badge";
import { Button } from "@/components/ui/Button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/Card";
import { FieldLabel, Input, Select } from "@/components/ui/Input";
import { useAuth } from "@/contexts/AuthContext";
import { useI18n } from "@/contexts/I18nContext";
import { usePrivacy } from "@/contexts/PrivacyContext";
import { useTheme } from "@/contexts/ThemeContext";

const TIMEZONES = ["Asia/Vientiane", "Asia/Bangkok", "Asia/Singapore", "UTC"];

export function ProfilePage() {
  const { user, setUser, logout } = useAuth();
  const { language, setLanguage, shared, ui } = useI18n();
  const { theme, setTheme } = useTheme();
  const { hidden, toggleHidden } = usePrivacy();
  const navigate = useNavigate();
  const queryClient = useQueryClient();

  const [displayName, setDisplayName] = useState(user?.display_name ?? "");
  const [preferredLanguage, setPreferredLanguage] = useState<SupportedLanguage>(
    user?.preferred_language ?? language,
  );
  const [timezone, setTimezone] = useState(user?.timezone ?? "Asia/Vientiane");
  const [saving, setSaving] = useState(false);
  const [feedback, setFeedback] = useState<{ kind: "success" | "error"; text: string } | null>(
    null,
  );

  // TOTP MFA state
  const [mfaSetupData, setMfaSetupData] = useState<{ secret: string; otpauth_uri: string } | null>(
    null,
  );
  const [mfaVerifyCode, setMfaVerifyCode] = useState("");
  const [mfaBackupCodes, setMfaBackupCodes] = useState<string[] | null>(null);
  const [mfaDisablePassword, setMfaDisablePassword] = useState("");
  const [mfaDisableCode, setMfaDisableCode] = useState("");
  const [mfaBusy, setMfaBusy] = useState(false);
  const [mfaFeedback, setMfaFeedback] = useState<{ kind: "success" | "error"; text: string } | null>(
    null,
  );

  const mfaStatusQuery = useQuery({
    queryKey: ["mfa-status"],
    queryFn: async () => {
      const { data, error } = await apiClient.GET("/api/v1/auth/mfa/status");
      if (error || !data) throw error ?? new Error("Failed to load MFA status");
      return data;
    },
  });

  async function handleStartTotpSetup() {
    if (mfaBusy) return;
    setMfaBusy(true);
    setMfaFeedback(null);
    setMfaBackupCodes(null);
    try {
      const { data, error } = await apiClient.POST("/api/v1/auth/mfa/totp/setup");
      if (error || !data) {
        setMfaFeedback({ kind: "error", text: extractApiError(error, language).message });
        return;
      }
      setMfaSetupData({ secret: data.secret, otpauth_uri: data.otpauth_uri });
    } finally {
      setMfaBusy(false);
    }
  }

  async function handleVerifyTotpSetup(e: FormEvent) {
    e.preventDefault();
    if (mfaBusy || !mfaVerifyCode.trim()) return;
    setMfaBusy(true);
    setMfaFeedback(null);
    try {
      const { data, error } = await apiClient.POST("/api/v1/auth/mfa/totp/verify-setup", {
        body: { code: mfaVerifyCode.trim() },
      });
      if (error || !data) {
        setMfaFeedback({ kind: "error", text: extractApiError(error, language).message });
        return;
      }
      setMfaBackupCodes(data.backup_codes);
      setMfaSetupData(null);
      setMfaVerifyCode("");
      setMfaFeedback({ kind: "success", text: ui.profile.mfaEnabledSuccess });
      if (user) setUser({ ...user, totp_enabled: true });
      await queryClient.invalidateQueries({ queryKey: ["mfa-status"] });
    } finally {
      setMfaBusy(false);
    }
  }

  async function handleDisableTotp(e: FormEvent) {
    e.preventDefault();
    if (mfaBusy || !mfaDisablePassword || !mfaDisableCode.trim()) return;
    setMfaBusy(true);
    setMfaFeedback(null);
    try {
      const { error } = await apiClient.POST("/api/v1/auth/mfa/totp/disable", {
        body: { password: mfaDisablePassword, code: mfaDisableCode.trim() },
      });
      if (error) {
        setMfaFeedback({ kind: "error", text: extractApiError(error, language).message });
        return;
      }
      setMfaDisablePassword("");
      setMfaDisableCode("");
      setMfaBackupCodes(null);
      setMfaFeedback({ kind: "success", text: ui.profile.mfaDisabledSuccess });
      if (user) setUser({ ...user, totp_enabled: false });
      await queryClient.invalidateQueries({ queryKey: ["mfa-status"] });
    } finally {
      setMfaBusy(false);
    }
  }

  async function handleSave(e: FormEvent) {
    e.preventDefault();
    setSaving(true);
    setFeedback(null);
    try {
      const { data, error } = await apiClient.PATCH("/api/v1/users/me", {
        body: {
          display_name: displayName.trim(),
          preferred_language: preferredLanguage,
          timezone,
        },
      });
      if (error || !data) {
        setFeedback({ kind: "error", text: extractApiError(error, language).message });
        return;
      }
      setUser(data);
      setLanguage(data.preferred_language);
      setFeedback({ kind: "success", text: ui.profile.savedSuccess });
    } finally {
      setSaving(false);
    }
  }

  async function handleSignOut() {
    await logout();
    navigate("/login", { replace: true });
  }

  return (
    <div className="mx-auto max-w-2xl space-y-5">
      <Card>
        <CardHeader>
          <CardTitle>{ui.profile.accountInfo}</CardTitle>
          {user && (
            <Badge variant={user.role === "ADMIN" ? "warn" : "info"}>{user.role}</Badge>
          )}
        </CardHeader>
        <CardContent className="space-y-4">
          {user && (
            <div className="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-line bg-elevated/60 p-3.5 text-xs">
              <div>
                <div className="font-semibold text-fg">{user.email}</div>
                <div className="mt-0.5 text-muted">
                  {ui.profile.memberSince}:{" "}
                  {formatDateOnly(user.created_at, {
                    locale: language,
                    timezone: user.timezone,
                  })}
                </div>
              </div>
              <div className="flex items-center gap-2">
                <Badge variant={user.email_verified ? "credit" : "warn"}>
                  {user.email_verified ? ui.auth.emailVerifiedBadge : ui.auth.emailUnverifiedBadge}
                </Badge>
                <Badge variant="credit">{user.status}</Badge>
              </div>
            </div>
          )}
          {user && !user.email_verified && (
            <div className="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-amber-500/35 bg-amber-500/10 p-3 text-xs text-amber-800 dark:text-amber-300">
              <span>{ui.auth.emailUnverifiedBanner}</span>
              <Link to="/verify-email" className="font-semibold underline">
                {ui.auth.verifyNowLink}
              </Link>
            </div>
          )}

          {feedback && (
            <div
              role={feedback.kind === "error" ? "alert" : "status"}
              className={`flex items-center gap-2 rounded-xl border p-3 text-xs ${
                feedback.kind === "error"
                  ? "border-rose-500/30 bg-rose-500/10 text-rose-600 dark:text-rose-300"
                  : "border-emerald-500/30 bg-emerald-500/10 text-emerald-700 dark:text-emerald-300"
              }`}
            >
              {feedback.kind === "error" ? (
                <AlertCircle className="h-4 w-4 shrink-0" />
              ) : (
                <Check className="h-4 w-4 shrink-0" />
              )}
              <span>{feedback.text}</span>
            </div>
          )}

          <form onSubmit={handleSave} className="space-y-4">
            <div>
              <FieldLabel htmlFor="p-name">{ui.auth.displayName}</FieldLabel>
              <Input
                id="p-name"
                required
                maxLength={100}
                value={displayName}
                onChange={(e) => setDisplayName(e.target.value)}
              />
            </div>

            <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
              <div>
                <FieldLabel htmlFor="p-lang">{ui.auth.preferredLanguage}</FieldLabel>
                <Select
                  id="p-lang"
                  value={preferredLanguage}
                  onChange={(e) => setPreferredLanguage(e.target.value as SupportedLanguage)}
                >
                  <option value="en">English (EN)</option>
                  <option value="th">ภาษาไทย (TH)</option>
                </Select>
              </div>
              <div>
                <FieldLabel htmlFor="p-tz">{ui.auth.timezone}</FieldLabel>
                <Select id="p-tz" value={timezone} onChange={(e) => setTimezone(e.target.value)}>
                  {TIMEZONES.map((tz) => (
                    <option key={tz} value={tz}>
                      {tz}
                    </option>
                  ))}
                </Select>
              </div>
            </div>

            <Button type="submit" disabled={saving}>
              {saving ? ui.profile.saving : ui.profile.saveChanges}
            </Button>
          </form>
        </CardContent>
      </Card>

      {/* Appearance & Privacy */}
      <Card>
        <CardHeader>
          <CardTitle>{ui.profile.appearance}</CardTitle>
        </CardHeader>
        <CardContent className="space-y-4">
          <div className="flex flex-wrap items-center justify-between gap-3">
            <div>
              <div className="text-sm font-medium text-fg">{ui.profile.themeLabel}</div>
            </div>
            <div className="inline-flex rounded-xl border border-line bg-elevated p-1">
              <button
                type="button"
                onClick={() => setTheme("dark")}
                className={`flex cursor-pointer items-center gap-1.5 rounded-lg px-3 py-1.5 text-xs font-semibold transition-colors ${
                  theme === "dark" ? "bg-accent text-accent-fg" : "text-muted hover:text-fg"
                }`}
              >
                <Moon className="h-3.5 w-3.5" />
                <span>{ui.profile.themeDark}</span>
              </button>
              <button
                type="button"
                onClick={() => setTheme("light")}
                className={`flex cursor-pointer items-center gap-1.5 rounded-lg px-3 py-1.5 text-xs font-semibold transition-colors ${
                  theme === "light" ? "bg-accent text-accent-fg" : "text-muted hover:text-fg"
                }`}
              >
                <Sun className="h-3.5 w-3.5" />
                <span>{ui.profile.themeLight}</span>
              </button>
            </div>
          </div>

          <div className="flex items-center justify-between gap-3 border-t border-line pt-4">
            <div>
              <div className="text-sm font-medium text-fg">{ui.profile.privacyLabel}</div>
              <p className="text-xs text-muted">{ui.profile.privacyDesc}</p>
            </div>
            <Button variant="secondary" size="sm" onClick={toggleHidden}>
              {hidden ? <EyeOff className="h-4 w-4" /> : <Eye className="h-4 w-4" />}
              <span>{hidden ? ui.controls.showBalances : ui.controls.hideBalances}</span>
            </Button>
          </div>
        </CardContent>
      </Card>

      {/* Two-Factor Authentication (TOTP MFA) */}
      <Card>
        <CardHeader>
          <CardTitle className="flex items-center gap-2">
            <ShieldCheck className="h-4 w-4 text-accent" />
            <span>{ui.profile.mfaTitle}</span>
          </CardTitle>
          <Badge
            data-testid="mfa-status-badge"
            variant={mfaStatusQuery.data?.totp_enabled ? "credit" : "neutral"}
          >
            {mfaStatusQuery.data?.totp_enabled
              ? ui.profile.mfaEnabledBadge
              : ui.profile.mfaDisabledBadge}
          </Badge>
        </CardHeader>
        <CardContent className="space-y-4">
          <p className="text-xs text-muted">{ui.profile.mfaDesc}</p>

          {mfaStatusQuery.data?.thresholds_by_currency && (
            <div className="flex flex-wrap gap-2 text-[11px] text-muted">
              {Object.entries(mfaStatusQuery.data.thresholds_by_currency).map(([ccy, amt]) => (
                <span key={ccy} className="rounded-lg border border-line bg-elevated px-2.5 py-1">
                  {ccy}: &gt; {amt}
                </span>
              ))}
            </div>
          )}

          {mfaFeedback && (
            <div
              role={mfaFeedback.kind === "error" ? "alert" : "status"}
              className={`flex items-center gap-2 rounded-xl border p-3 text-xs ${
                mfaFeedback.kind === "error"
                  ? "border-rose-500/30 bg-rose-500/10 text-rose-600 dark:text-rose-300"
                  : "border-emerald-500/30 bg-emerald-500/10 text-emerald-700 dark:text-emerald-300"
              }`}
            >
              <span>{mfaFeedback.text}</span>
            </div>
          )}

          {mfaBackupCodes && (
            <div
              data-testid="mfa-backup-codes"
              className="space-y-2 rounded-xl border border-amber-500/35 bg-amber-500/10 p-3.5 text-xs"
            >
              <div className="font-semibold text-fg">{ui.profile.mfaBackupCodesTitle}</div>
              <p className="text-muted">{ui.profile.mfaBackupCodesDesc}</p>
              <div className="grid grid-cols-2 gap-1.5 font-mono-code text-fg">
                {mfaBackupCodes.map((code) => (
                  <div key={code} className="rounded-lg border border-line bg-surface px-2 py-1 text-center">
                    {code}
                  </div>
                ))}
              </div>
            </div>
          )}

          {!mfaStatusQuery.data?.totp_enabled ? (
            !mfaSetupData ? (
              <Button
                type="button"
                data-testid="mfa-start-setup-btn"
                variant="secondary"
                disabled={mfaBusy}
                onClick={handleStartTotpSetup}
              >
                <KeyRound className="h-4 w-4" />
                <span>{ui.profile.mfaSetupBtn}</span>
              </Button>
            ) : (
              <form onSubmit={handleVerifyTotpSetup} className="space-y-3 rounded-xl border border-line bg-elevated/60 p-4">
                <div>
                  <FieldLabel>{ui.profile.mfaSecretLabel}</FieldLabel>
                  <div
                    data-testid="mfa-setup-secret"
                    className="rounded-lg border border-line bg-surface px-3 py-2 font-mono-code text-xs text-fg select-all"
                  >
                    {mfaSetupData.secret}
                  </div>
                </div>
                <div>
                  <FieldLabel>{ui.profile.mfaOtpUriLabel}</FieldLabel>
                  <div className="break-all rounded-lg border border-line bg-surface px-3 py-2 font-mono-code text-[11px] text-muted select-all">
                    {mfaSetupData.otpauth_uri}
                  </div>
                </div>
                <div>
                  <FieldLabel htmlFor="mfa-verify-code">{ui.profile.mfaCodeLabel}</FieldLabel>
                  <Input
                    id="mfa-verify-code"
                    value={mfaVerifyCode}
                    onChange={(e) => setMfaVerifyCode(e.target.value)}
                    placeholder="123456"
                    maxLength={16}
                    required
                  />
                </div>
                <Button type="submit" data-testid="mfa-verify-setup-btn" disabled={mfaBusy}>
                  {ui.profile.mfaVerifyBtn}
                </Button>
              </form>
            )
          ) : (
            <form onSubmit={handleDisableTotp} className="space-y-3 rounded-xl border border-line bg-elevated/60 p-4">
              <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
                <div>
                  <FieldLabel htmlFor="mfa-disable-pw">{ui.profile.mfaDisablePassword}</FieldLabel>
                  <Input
                    id="mfa-disable-pw"
                    type="password"
                    value={mfaDisablePassword}
                    onChange={(e) => setMfaDisablePassword(e.target.value)}
                    required
                  />
                </div>
                <div>
                  <FieldLabel htmlFor="mfa-disable-code">{ui.profile.mfaDisableCode}</FieldLabel>
                  <Input
                    id="mfa-disable-code"
                    value={mfaDisableCode}
                    onChange={(e) => setMfaDisableCode(e.target.value)}
                    placeholder="123456"
                    required
                  />
                </div>
              </div>
              <Button
                type="submit"
                data-testid="mfa-disable-btn"
                variant="danger"
                size="sm"
                disabled={mfaBusy}
              >
                {ui.profile.mfaDisableBtn}
              </Button>
            </form>
          )}
        </CardContent>
      </Card>

      {/* Sign Out */}
      <Card>
        <CardContent className="flex flex-wrap items-center justify-between gap-3 p-5">
          <div>
            <div className="text-sm font-semibold text-fg">{ui.profile.signOutTitle}</div>
            <p className="text-xs text-muted">{ui.profile.signOutDesc}</p>
          </div>
          <Button variant="danger" onClick={handleSignOut} data-testid="sign-out-btn">
            <LogOut className="h-4 w-4" />
            <span>{shared.auth.logout}</span>
          </Button>
        </CardContent>
      </Card>
    </div>
  );
}
