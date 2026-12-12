import { useState } from "react";
import { KeyboardAvoidingView, Platform, Pressable, ScrollView, View } from "react-native";
import { Link, useLocalSearchParams } from "expo-router";
import { AlertCircle, CheckCircle2 } from "lucide-react-native";
import { apiClient, extractApiError } from "@/api/client";
import { Button, Card, FieldLabel, Input, Text } from "@/components/ui/primitives";
import { useI18n } from "@/contexts/I18nContext";

export default function ResetPasswordScreen() {
  const params = useLocalSearchParams<{ token?: string }>();
  const { language, ui } = useI18n();
  const [token, setToken] = useState(params.token ?? "");
  const [newPassword, setNewPassword] = useState("");
  const [submitting, setSubmitting] = useState(false);
  const [doneMsg, setDoneMsg] = useState<string | null>(null);
  const [errMsg, setErrMsg] = useState<string | null>(null);

  async function handleSubmit() {
    if (!token.trim() || submitting) return;
    if (newPassword.length < 12) {
      setErrMsg(ui.auth.passwordHint);
      return;
    }
    setSubmitting(true);
    setErrMsg(null);
    setDoneMsg(null);
    try {
      const { data, error } = await apiClient.POST("/api/v1/auth/reset-password", {
        body: { token: token.trim(), new_password: newPassword },
      });
      if (error || !data) {
        setErrMsg(extractApiError(error, language).message);
        return;
      }
      setDoneMsg(data.message);
      setNewPassword("");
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
          <Text className="text-xl font-bold text-fg">{ui.auth.resetPasswordTitle}</Text>

          {errMsg ? (
            <View className="flex-row items-start gap-2 rounded-xl border border-rose-500/35 bg-rose-500/10 p-3">
              <AlertCircle size={16} color="#f43f5e" />
              <Text className="flex-1 text-xs text-rose-600 dark:text-rose-300">{errMsg}</Text>
            </View>
          ) : null}

          {doneMsg ? (
            <View className="flex-row items-start gap-2 rounded-xl border border-emerald-500/35 bg-emerald-500/10 p-3">
              <CheckCircle2 size={16} color="#10b981" />
              <Text className="flex-1 text-xs text-emerald-700 dark:text-emerald-300">{doneMsg}</Text>
            </View>
          ) : null}

          <View>
            <FieldLabel>{ui.auth.resetTokenLabel}</FieldLabel>
            <Input value={token} onChangeText={setToken} autoCapitalize="none" />
          </View>

          <View>
            <FieldLabel>{ui.auth.newPasswordLabel}</FieldLabel>
            <Input
              value={newPassword}
              onChangeText={setNewPassword}
              secureTextEntry
              autoCapitalize="none"
              placeholder={ui.auth.passwordHint}
            />
          </View>

          <Button
            loading={submitting}
            disabled={!token.trim() || newPassword.length < 12}
            onPress={() => void handleSubmit()}
          >
            {submitting ? ui.auth.resettingPassword : ui.auth.resetPasswordBtn}
          </Button>
        </Card>

        <View className="mt-5 items-center">
          <Link href="/(auth)/login" asChild>
            <Pressable accessibilityRole="link">
              <Text className="text-xs font-bold text-link">{ui.auth.backToLogin}</Text>
            </Pressable>
          </Link>
        </View>
      </ScrollView>
    </KeyboardAvoidingView>
  );
}
