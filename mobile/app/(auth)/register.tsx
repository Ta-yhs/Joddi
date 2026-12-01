import { useState } from "react";
import { KeyboardAvoidingView, Platform, Pressable, ScrollView, View } from "react-native";
import { Link } from "expo-router";
import { AlertCircle } from "lucide-react-native";
import type { SupportedLanguage } from "@joddi/shared";
import { extractApiError } from "@/api/client";
import { Button, Card, FieldLabel, Input, Text } from "@/components/ui/primitives";
import { useAuth } from "@/contexts/AuthContext";
import { useI18n } from "@/contexts/I18nContext";

export default function RegisterScreen() {
  const { register } = useAuth();
  const { language, shared, ui } = useI18n();

  const [displayName, setDisplayName] = useState("");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [preferredLanguage, setPreferredLanguage] = useState<SupportedLanguage>(language);
  const [submitting, setSubmitting] = useState(false);
  const [errorText, setErrorText] = useState<string | null>(null);

  const canSubmit = displayName.trim().length > 0 && email.trim().length > 0 && password.length >= 12;

  async function handleRegister() {
    if (!canSubmit || submitting) return;
    setSubmitting(true);
    setErrorText(null);
    try {
      const result = await register({
        display_name: displayName.trim(),
        email: email.trim(),
        password,
        preferred_language: preferredLanguage,
        timezone: "Asia/Vientiane",
      });
      if (result.error) {
        setErrorText(extractApiError(result.error, language).message);
      }
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <KeyboardAvoidingView
      behavior={Platform.OS === "ios" ? "padding" : undefined}
      className="flex-1 bg-canvas"
    >
      <ScrollView contentContainerClassName="flex-grow justify-center p-5">
        <Card className="gap-4 p-5">
          <Text className="text-xl font-bold text-fg">{shared.auth.register}</Text>

          {errorText ? (
            <View
              accessibilityRole="alert"
              className="flex-row items-start gap-2 rounded-xl border border-rose-500/35 bg-rose-500/10 p-3"
            >
              <AlertCircle size={16} color="#f43f5e" />
              <Text className="flex-1 text-xs text-rose-600 dark:text-rose-300">{errorText}</Text>
            </View>
          ) : null}

          <View>
            <FieldLabel>{ui.auth.displayName}</FieldLabel>
            <Input
              value={displayName}
              onChangeText={setDisplayName}
              placeholder="Somsak Phomvihan"
              maxLength={100}
            />
          </View>

          <View>
            <FieldLabel>{ui.auth.email}</FieldLabel>
            <Input
              value={email}
              onChangeText={setEmail}
              keyboardType="email-address"
              autoCapitalize="none"
              autoCorrect={false}
              placeholder="name@example.com"
            />
          </View>

          <View>
            <FieldLabel>{ui.auth.password}</FieldLabel>
            <Input
              value={password}
              onChangeText={setPassword}
              secureTextEntry
              autoCapitalize="none"
              placeholder={ui.auth.passwordHint}
            />
          </View>

          <View>
            <FieldLabel>{ui.auth.preferredLanguage}</FieldLabel>
            <View className="flex-row gap-2">
              {(["en", "th"] as const).map((lang) => (
                <Pressable
                  key={lang}
                  onPress={() => setPreferredLanguage(lang)}
                  className={`flex-1 items-center rounded-xl border py-2.5 ${
                    preferredLanguage === lang
                      ? "border-accent bg-accent"
                      : "border-line bg-elevated"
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

          <Button loading={submitting} disabled={!canSubmit} onPress={handleRegister}>
            {submitting ? ui.auth.creatingAccount : shared.auth.register}
          </Button>
        </Card>

        <View className="mt-5 flex-row items-center justify-center gap-1.5">
          <Text className="text-xs text-muted">{ui.auth.haveAccount}</Text>
          <Link href="/(auth)/login" asChild>
            <Pressable accessibilityRole="link">
              <Text className="text-xs font-bold text-link">{shared.auth.login}</Text>
            </Pressable>
          </Link>
        </View>
      </ScrollView>
    </KeyboardAvoidingView>
  );
}
