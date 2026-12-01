import { useState } from "react";
import { Pressable, ScrollView, View } from "react-native";
import { useRouter } from "expo-router";
import { ArrowLeft, Eye, EyeOff, LogOut, Moon, Sun } from "lucide-react-native";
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
  const { hidden, toggleHidden } = usePrivacy();
  const router = useRouter();

  const [displayName, setDisplayName] = useState(user?.display_name ?? "");
  const [preferredLanguage, setPreferredLanguage] = useState<SupportedLanguage>(
    user?.preferred_language ?? language,
  );
  const [timezone, setTimezone] = useState(user?.timezone ?? "Asia/Vientiane");
  const [saving, setSaving] = useState(false);
  const [feedback, setFeedback] = useState<{ kind: "ok" | "err"; text: string } | null>(null);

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
          <View className="rounded-xl border border-line bg-elevated p-3">
            <Text className="text-xs font-bold text-fg">{user.email}</Text>
            <Text className="mt-0.5 text-[11px] text-muted">
              {ui.profile.memberSince}:{" "}
              {formatDateOnly(user.created_at, { locale: language, timezone: user.timezone })}
            </Text>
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
      </Card>

      <Button variant="danger" onPress={() => void logout()}>
        <LogOut size={16} color="#ffffff" />
        <Text>{shared.auth.logout}</Text>
      </Button>
    </ScrollView>
  );
}
