import { useState, type FormEvent } from "react";
import { useNavigate } from "react-router-dom";
import { AlertCircle, Check, Eye, EyeOff, LogOut, Moon, Sun } from "lucide-react";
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

  const [displayName, setDisplayName] = useState(user?.display_name ?? "");
  const [preferredLanguage, setPreferredLanguage] = useState<SupportedLanguage>(
    user?.preferred_language ?? language,
  );
  const [timezone, setTimezone] = useState(user?.timezone ?? "Asia/Vientiane");
  const [saving, setSaving] = useState(false);
  const [feedback, setFeedback] = useState<{ kind: "success" | "error"; text: string } | null>(
    null,
  );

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
              <Badge variant="credit">{user.status}</Badge>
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
