import { useState } from "react";
import { Pressable, ScrollView, View } from "react-native";
import * as Clipboard from "expo-clipboard";
import { useRouter } from "expo-router";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { ArrowLeft, Copy, Eye, EyeOff, Fingerprint, LogOut, Moon, ShieldCheck, Sun } from "lucide-react-native";
import { formatDateOnly, type SupportedLanguage } from "@joddi/shared";
import { apiClient, extractApiError } from "@/api/client";
import { Badge, Button, Card, FieldLabel, Input, Text } from "@/components/ui/primitives";
import { useAuth } from "@/contexts/AuthContext";
import { useI18n } from "@/contexts/I18nContext";
import { usePrivacy } from "@/contexts/PrivacyContext";
import { useTheme } from "@/contexts/ThemeContext";

const TIMEZONES = ["Asia/Vientiane", "Asia/Bangkok", "Asia/Singapore", "UTC"];

export default function ProfileScreen() {
  const { user, setUser, logout } = useAuth();
  const { language, setLanguage, shared, ui } = useI18n();
  const { theme, setTheme } = useTheme();
  const {
    hidden,
    toggleHidden,
    biometricSupported,
    biometricEnabled,
    setBiometricEnabled,
  } = usePrivacy();
  const router = useRouter();
  const queryClient = useQueryClient();

  const [displayName, setDisplayName] = useState(user?.display_name ?? "");
  const [preferredLanguage, setPreferredLanguage] = useState<SupportedLanguage>(
    user?.preferred_language ?? language,
  );
  const [timezone, setTimezone] = useState(user?.timezone ?? "Asia/Vientiane");
  const [saving, setSaving] = useState(false);
  const [togglingBiometric, setTogglingBiometric] = useState(false);
  const [feedback, setFeedback] = useState<{ kind: "ok" | "err"; text: string } | null>(null);

  const [mfaSetup, setMfaSetup] = useState<{ secret: string } | null>(null);
  const [mfaCode, setMfaCode] = useState("");
  const [mfaBackupCodes, setMfaBackupCodes] = useState<string[] | null>(null);
  const [mfaDisablePassword, setMfaDisablePassword] = useState("");
  const [mfaDisableCode, setMfaDisableCode] = useState("");
  const [mfaBusy, setMfaBusy] = useState(false);
  const [copiedSecret, setCopiedSecret] = useState(false);

  const mfaStatusQuery = useQuery({
    queryKey: ["mfa-status"],
    queryFn: async () => {
      const { data, error } = await apiClient.GET("/api/v1/auth/mfa/status");
      if (error || !data) throw error ?? new Error("Failed to load MFA status");
      return data;
    },
  });

  async function handleStartMfaSetup() {
    if (mfaBusy) return;
    setMfaBusy(true);
    setFeedback(null);
    setMfaBackupCodes(null);
    try {
      const { data, error } = await apiClient.POST("/api/v1/auth/mfa/totp/setup");
      if (error || !data) {
        setFeedback({ kind: "err", text: extractApiError(error, language).message });
        return;
      }
      setMfaSetup({ secret: data.secret });
    } finally {
      setMfaBusy(false);
    }
  }

  async function handleVerifyMfaSetup() {
    if (mfaBusy || !mfaCode.trim()) return;
    setMfaBusy(true);
    setFeedback(null);
    try {
      const { data, error } = await apiClient.POST("/api/v1/auth/mfa/totp/verify-setup", {
        body: { code: mfaCode.trim() },
      });
      if (error || !data) {
        setFeedback({ kind: "err", text: extractApiError(error, language).message });
        return;
      }
      setMfaBackupCodes(data.backup_codes);
      setMfaSetup(null);
      setMfaCode("");
      if (user) setUser({ ...user, totp_enabled: true });
      setFeedback({ kind: "ok", text: ui.profile.mfaEnabledSuccess });
      await queryClient.invalidateQueries({ queryKey: ["mfa-status"] });
    } finally {
      setMfaBusy(false);
    }
  }

  async function handleDisableMfa() {
    if (mfaBusy || !mfaDisablePassword || !mfaDisableCode.trim()) return;
    setMfaBusy(true);
    setFeedback(null);
    try {
      const { error } = await apiClient.POST("/api/v1/auth/mfa/totp/disable", {
        body: { password: mfaDisablePassword, code: mfaDisableCode.trim() },
      });
      if (error) {
        setFeedback({ kind: "err", text: extractApiError(error, language).message });
        return;
      }
      setMfaDisablePassword("");
      setMfaDisableCode("");
      setMfaBackupCodes(null);
      if (user) setUser({ ...user, totp_enabled: false });
      setFeedback({ kind: "ok", text: ui.profile.mfaDisabledSuccess });
      await queryClient.invalidateQueries({ queryKey: ["mfa-status"] });
    } finally {
      setMfaBusy(false);
    }
  }

  async function handleToggleBiometric() {
    if (togglingBiometric) return;
    setTogglingBiometric(true);
    setFeedback(null);
    try {
      const next = !biometricEnabled;
      const result = await setBiometricEnabled(next);
      if (!result.ok) {
        setFeedback({
          kind: "err",
          text:
            result.reason === "unavailable"
              ? ui.profile.biometricUnavailable
              : ui.profile.biometricVerifyFailed,
        });
        return;
      }
      setFeedback({
        kind: "ok",
        text: next ? ui.profile.biometricEnabledNotice : ui.profile.biometricDisabledNotice,
      });
    } finally {
      setTogglingBiometric(false);
    }
  }

  async function handleSave() {
    if (!displayName.trim() || saving) return;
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
        setFeedback({ kind: "err", text: extractApiError(error, language).message });
        return;
      }
      setUser(data);
      setLanguage(data.preferred_language);
      setFeedback({ kind: "ok", text: ui.profile.saved });
    } finally {
      setSaving(false);
    }
  }

  return (
    <ScrollView className="flex-1 bg-canvas" contentContainerClassName="gap-4 p-4 pb-8">
      <Pressable
        onPress={() => router.back()}
        accessibilityRole="button"
        className="flex-row items-center gap-2 self-start rounded-xl border border-line bg-surface px-3 py-2"
      >
        <ArrowLeft size={16} color="#64748b" />
        <Text className="text-xs font-semibold text-fg">{shared.common.back}</Text>
      </Pressable>

      <Card className="gap-4">
        <View className="flex-row items-center justify-between">
          <Text className="text-base font-bold text-fg">{ui.profile.title}</Text>
          {user ? <Badge variant="info">{user.role}</Badge> : null}
        </View>

        {user ? (
          <View className="gap-2 rounded-xl border border-line bg-elevated p-3">
            <View className="flex-row items-center justify-between gap-2">
              <Text className="flex-1 text-xs font-bold text-fg">{user.email}</Text>
              <Badge variant={user.email_verified ? "credit" : "warn"}>
                {user.email_verified ? ui.auth.emailVerifiedBadge : ui.auth.emailUnverifiedBadge}
              </Badge>
            </View>
            <Text className="text-[11px] text-muted">
              {ui.profile.memberSince}:{" "}
              {formatDateOnly(user.created_at, { locale: language, timezone: user.timezone })}
            </Text>
            {!user.email_verified ? (
              <Button variant="secondary" size="sm" onPress={() => router.push("/verify-email")}>
                {ui.auth.verifyNowBtn}
              </Button>
            ) : null}
          </View>
        ) : null}

        {feedback ? (
          <View
            className={`rounded-xl border p-3 ${
              feedback.kind === "err"
                ? "border-rose-500/35 bg-rose-500/10"
                : "border-emerald-500/35 bg-emerald-500/10"
            }`}
          >
            <Text
              className={`text-xs ${
                feedback.kind === "err"
                  ? "text-rose-600 dark:text-rose-300"
                  : "text-emerald-700 dark:text-emerald-300"
              }`}
            >
              {feedback.text}
            </Text>
          </View>
        ) : null}

        <View>
          <FieldLabel>{ui.auth.displayName}</FieldLabel>
          <Input value={displayName} onChangeText={setDisplayName} maxLength={100} />
        </View>

        <View>
          <FieldLabel>{ui.auth.preferredLanguage}</FieldLabel>
          <View className="flex-row gap-2">
            {(["en", "th"] as const).map((lang) => (
              <Pressable
                key={lang}
                onPress={() => setPreferredLanguage(lang)}
                className={`flex-1 items-center rounded-xl border py-2.5 ${
                  preferredLanguage === lang ? "border-accent bg-accent" : "border-line bg-elevated"
                }`}
              >
                <Text
                  className={`text-xs font-bold ${
                    preferredLanguage === lang ? "text-accent-fg" : "text-fg"
                  }`}
                >
                  {lang === "en" ? "English (EN)" : "ภาษาไทย (TH)"}
                </Text>
              </Pressable>
            ))}
          </View>
        </View>

        <View>
          <FieldLabel>{ui.auth.timezone}</FieldLabel>
          <View className="flex-row flex-wrap gap-2">
            {TIMEZONES.map((tz) => (
              <Pressable
                key={tz}
                onPress={() => setTimezone(tz)}
                className={`rounded-full border px-3 py-1.5 ${
                  timezone === tz ? "border-accent bg-accent" : "border-line bg-elevated"
                }`}
              >
                <Text className={`text-xs font-semibold ${timezone === tz ? "text-accent-fg" : "text-muted"}`}>
                  {tz}
                </Text>
              </Pressable>
            ))}
          </View>
        </View>

        <Button loading={saving} onPress={() => void handleSave()}>
          {saving ? ui.profile.saving : ui.profile.saveChanges}
        </Button>
      </Card>

      <Card className="gap-3">
        <Text className="text-sm font-bold text-fg">{ui.profile.appearance}</Text>
        <View className="flex-row gap-2">
          <Button
            variant={theme === "dark" ? "primary" : "secondary"}
            size="sm"
            className="flex-1"
            onPress={() => setTheme("dark")}
          >
            <Moon size={14} color={theme === "dark" ? "#ffffff" : "#64748b"} />
            <Text>{ui.profile.darkTheme}</Text>
          </Button>
          <Button
            variant={theme === "light" ? "primary" : "secondary"}
            size="sm"
            className="flex-1"
            onPress={() => setTheme("light")}
          >
            <Sun size={14} color={theme === "light" ? "#ffffff" : "#64748b"} />
            <Text>{ui.profile.lightTheme}</Text>
          </Button>
        </View>

        <Button variant="secondary" size="sm" onPress={toggleHidden}>
          {hidden ? <EyeOff size={14} color="#64748b" /> : <Eye size={14} color="#64748b" />}
          <Text>{hidden ? ui.profile.showBalances : ui.profile.hideBalances}</Text>
        </Button>

        <View className="mt-1 gap-2 rounded-xl border border-line bg-elevated p-3">
          <View className="flex-row items-center justify-between gap-2">
            <View className="flex-1">
              <Text className="text-xs font-bold text-fg">{ui.profile.biometricUnlock}</Text>
              <Text className="mt-0.5 text-[11px] text-muted">{ui.profile.biometricDesc}</Text>
            </View>
            <Button
              testID="biometric-toggle-btn"
              variant={biometricEnabled ? "primary" : "secondary"}
              size="sm"
              loading={togglingBiometric}
              disabled={!biometricSupported || togglingBiometric}
              onPress={() => void handleToggleBiometric()}
            >
              <Fingerprint size={14} color={biometricEnabled ? "#ffffff" : "#64748b"} />
              <Text>{biometricEnabled ? "ON" : "OFF"}</Text>
            </Button>
          </View>
          {!biometricSupported ? (
            <Text className="text-[11px] text-amber-500">{ui.profile.biometricUnavailable}</Text>
          ) : null}
        </View>
      </Card>

      <Card className="gap-3">
        <View className="flex-row items-center justify-between">
          <View className="flex-row items-center gap-2">
            <ShieldCheck size={16} color="#3b82f6" />
            <Text className="text-sm font-bold text-fg">{ui.profile.mfaTitle}</Text>
          </View>
          <Badge variant={mfaStatusQuery.data?.totp_enabled ? "credit" : "neutral"}>
            {mfaStatusQuery.data?.totp_enabled
              ? ui.profile.mfaEnabledBadge
              : ui.profile.mfaDisabledBadge}
          </Badge>
        </View>
        <Text className="text-xs text-muted">{ui.profile.mfaDesc}</Text>

        {mfaBackupCodes ? (
          <View className="gap-2 rounded-xl border border-amber-500/35 bg-amber-500/10 p-3">
            <Text className="text-xs font-bold text-fg">{ui.profile.mfaBackupCodesTitle}</Text>
            <View className="flex-row flex-wrap gap-1.5">
              {mfaBackupCodes.map((code) => (
                <Text
                  key={code}
                  className="rounded-lg border border-line bg-surface px-2 py-1 text-xs font-semibold text-fg"
                >
                  {code}
                </Text>
              ))}
            </View>
          </View>
        ) : null}

        {!mfaStatusQuery.data?.totp_enabled ? (
          !mfaSetup ? (
            <Button
              variant="secondary"
              size="sm"
              loading={mfaBusy}
              onPress={() => void handleStartMfaSetup()}
            >
              {ui.profile.mfaSetupBtn}
            </Button>
          ) : (
            <View className="gap-2.5 rounded-xl border border-line bg-elevated p-3">
              <FieldLabel>{ui.profile.mfaSecretLabel}</FieldLabel>
              <Pressable
                onPress={async () => {
                  await Clipboard.setStringAsync(mfaSetup.secret);
                  setCopiedSecret(true);
                  setTimeout(() => setCopiedSecret(false), 1500);
                }}
                className="flex-row items-center justify-between rounded-lg border border-line bg-surface px-3 py-2"
              >
                <Text className="flex-1 text-xs font-bold text-fg">{mfaSetup.secret}</Text>
                <Copy size={14} color="#64748b" />
              </Pressable>
              {copiedSecret ? <Text className="text-[11px] text-emerald-500">{ui.profile.mfaCopied}</Text> : null}

              <FieldLabel>{ui.profile.mfaCodeLabel}</FieldLabel>
              <Input
                value={mfaCode}
                onChangeText={setMfaCode}
                keyboardType="number-pad"
                maxLength={16}
                placeholder="123456"
              />
              <Button loading={mfaBusy} onPress={() => void handleVerifyMfaSetup()}>
                {ui.profile.mfaVerifyBtn}
              </Button>
            </View>
          )
        ) : (
          <View className="gap-2.5 rounded-xl border border-line bg-elevated p-3">
            <FieldLabel>{ui.profile.mfaDisablePassword}</FieldLabel>
            <Input
              value={mfaDisablePassword}
              onChangeText={setMfaDisablePassword}
              secureTextEntry
            />
            <FieldLabel>{ui.profile.mfaCodeLabel}</FieldLabel>
            <Input
              value={mfaDisableCode}
              onChangeText={setMfaDisableCode}
              placeholder="123456"
            />
            <Button variant="danger" size="sm" loading={mfaBusy} onPress={() => void handleDisableMfa()}>
              {ui.profile.mfaDisableBtn}
            </Button>
          </View>
        )}
      </Card>

      <Button variant="danger" onPress={() => void logout()}>
        <LogOut size={16} color="#ffffff" />
        <Text>{shared.auth.logout}</Text>
      </Button>
    </ScrollView>
  );
}
