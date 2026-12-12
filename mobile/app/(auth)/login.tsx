import { useState } from "react";
import { KeyboardAvoidingView, Platform, Pressable, ScrollView, View } from "react-native";
import { Link } from "expo-router";
import { AlertCircle, Globe, Landmark } from "lucide-react-native";
import { extractApiError } from "@/api/client";
import { Button, Card, FieldLabel, Input, Text } from "@/components/ui/primitives";
import { useAuth } from "@/contexts/AuthContext";
import { useI18n } from "@/contexts/I18nContext";

export default function LoginScreen() {
  const { login, sessionNotice, clearSessionNotice } = useAuth();
  const { language, toggleLanguage, shared, ui } = useI18n();

  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [submitting, setSubmitting] = useState(false);
  const [errorText, setErrorText] = useState<string | null>(null);

  async function handleLogin() {
    if (!email.trim() || !password || submitting) return;
    setSubmitting(true);
    setErrorText(null);
    clearSessionNotice();
    try {
      const result = await login(email, password);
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
        <View className="mb-6 flex-row items-center justify-between">
          <View className="flex-row items-center gap-2.5">
            <View className="h-10 w-10 items-center justify-center rounded-2xl bg-accent">
              <Landmark size={20} color="#ffffff" />
            </View>
            <View>
              <Text className="text-lg font-extrabold text-fg">{shared.common.appName}</Text>
              <Text className="text-xs text-muted">{ui.auth.subtitle}</Text>
            </View>
          </View>
          <Pressable
            onPress={toggleLanguage}
            accessibilityRole="button"
            className="flex-row items-center gap-1 rounded-xl border border-line bg-surface px-3 py-1.5"
          >
            <Globe size={14} color="#64748b" />
            <Text className="text-xs font-bold text-fg">{language.toUpperCase()}</Text>
          </Pressable>
        </View>

        <Card className="gap-4 p-5">
          <Text className="text-xl font-bold text-fg">{shared.auth.login}</Text>

          {sessionNotice || errorText ? (
            <View
              accessibilityRole="alert"
              className="flex-row items-start gap-2 rounded-xl border border-rose-500/35 bg-rose-500/10 p-3"
            >
              <AlertCircle size={16} color="#f43f5e" />
              <Text className="flex-1 text-xs text-rose-600 dark:text-rose-300">
                {errorText ?? sessionNotice}
              </Text>
            </View>
          ) : null}

          <View>
            <FieldLabel>{ui.auth.email}</FieldLabel>
            <Input
              testID="login-email-input"
              value={email}
              onChangeText={setEmail}
              keyboardType="email-address"
              autoCapitalize="none"
              autoCorrect={false}
              placeholder="name@example.com"
            />
          </View>

          <View>
            <View className="flex-row items-center justify-between">
              <FieldLabel>{ui.auth.password}</FieldLabel>
              <Link href="/(auth)/forgot-password" asChild>
                <Pressable accessibilityRole="link">
                  <Text className="mb-1.5 text-xs font-semibold text-link">
                    {ui.auth.forgotPasswordLink}
                  </Text>
                </Pressable>
              </Link>
            </View>
            <Input
              testID="login-password-input"
              value={password}
              onChangeText={setPassword}
              secureTextEntry
              autoCapitalize="none"
              placeholder="••••••••••••"
            />
          </View>

          <Button
            testID="login-submit-btn"
            loading={submitting}
            disabled={!email.trim() || !password}
            onPress={handleLogin}
          >
            {submitting ? ui.auth.signingIn : shared.auth.login}
          </Button>
        </Card>

        <View className="mt-5 flex-row items-center justify-center gap-1.5">
          <Text className="text-xs text-muted">{ui.auth.noAccount}</Text>
          <Link href="/(auth)/register" asChild>
            <Pressable accessibilityRole="link">
              <Text className="text-xs font-bold text-link">{shared.auth.register}</Text>
            </Pressable>
          </Link>
        </View>
      </ScrollView>
    </KeyboardAvoidingView>
  );
}
