import { useState } from "react";
import { KeyboardAvoidingView, Platform, Pressable, ScrollView, View } from "react-native";
import { Link } from "expo-router";
import { AlertCircle, CheckCircle2 } from "lucide-react-native";
import { apiClient, extractApiError } from "@/api/client";
import { Button, Card, FieldLabel, Input, Text } from "@/components/ui/primitives";
import { useI18n } from "@/contexts/I18nContext";

export default function ForgotPasswordScreen() {
  const { language, ui } = useI18n();
  const [email, setEmail] = useState("");
  const [submitting, setSubmitting] = useState(false);
  const [sentMsg, setSentMsg] = useState<string | null>(null);
  const [errMsg, setErrMsg] = useState<string | null>(null);

  async function handleSubmit() {
    if (!email.trim() || submitting) return;
    setSubmitting(true);
    setErrMsg(null);
    setSentMsg(null);
    try {
      const { data, error } = await apiClient.POST("/api/v1/auth/forgot-password", {
        body: { email: email.trim() },
      });
      if (error || !data) {
        setErrMsg(extractApiError(error, language).message);
        return;
      }
      setSentMsg(data.message);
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
          <Text className="text-xl font-bold text-fg">{ui.auth.forgotPasswordTitle}</Text>
          <Text className="text-xs text-muted">{ui.auth.forgotPasswordSubtitle}</Text>

          {errMsg ? (
            <View className="flex-row items-start gap-2 rounded-xl border border-rose-500/35 bg-rose-500/10 p-3">
              <AlertCircle size={16} color="#f43f5e" />
              <Text className="flex-1 text-xs text-rose-600 dark:text-rose-300">{errMsg}</Text>
            </View>
          ) : null}

          {sentMsg ? (
            <View className="flex-row items-start gap-2 rounded-xl border border-emerald-500/35 bg-emerald-500/10 p-3">
              <CheckCircle2 size={16} color="#10b981" />
              <Text className="flex-1 text-xs text-emerald-700 dark:text-emerald-300">{sentMsg}</Text>
            </View>
          ) : null}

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

          <Button loading={submitting} disabled={!email.trim()} onPress={() => void handleSubmit()}>
            {submitting ? ui.auth.sendingReset : ui.auth.sendResetBtn}
          </Button>
        </Card>

        <View className="mt-5 flex-row items-center justify-between px-1">
          <Link href="/(auth)/login" asChild>
            <Pressable accessibilityRole="link">
              <Text className="text-xs font-bold text-link">{ui.auth.backToLogin}</Text>
            </Pressable>
          </Link>
          <Link href="/(auth)/reset-password" asChild>
            <Pressable accessibilityRole="link">
              <Text className="text-xs font-bold text-link">{ui.auth.haveResetToken}</Text>
            </Pressable>
          </Link>
        </View>
      </ScrollView>
    </KeyboardAvoidingView>
  );
}
