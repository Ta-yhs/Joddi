import { useState } from "react";
import { Pressable, ScrollView, View } from "react-native";
import { useLocalSearchParams, useRouter } from "expo-router";
import { AlertCircle, ArrowLeft, CheckCircle2 } from "lucide-react-native";
import { apiClient, extractApiError } from "@/api/client";
import { Button, Card, FieldLabel, Input, Text } from "@/components/ui/primitives";
import { useAuth } from "@/contexts/AuthContext";
import { useI18n } from "@/contexts/I18nContext";

export default function VerifyEmailScreen() {
  const params = useLocalSearchParams<{ token?: string }>();
  const router = useRouter();
  const { user, setUser } = useAuth();
  const { language, shared, ui } = useI18n();

  const [token, setToken] = useState(params.token ?? "");
  const [email, setEmail] = useState(user?.email ?? "");
  const [busy, setBusy] = useState(false);
  const [okMsg, setOkMsg] = useState<string | null>(null);
  const [errMsg, setErrMsg] = useState<string | null>(null);

  async function handleVerify() {
    if (!token.trim() || busy) return;
    setBusy(true);
    setErrMsg(null);
    setOkMsg(null);
    try {
      const { data, error } = await apiClient.POST("/api/v1/auth/verify-email", {
        body: { token: token.trim() },
      });
      if (error || !data) {
        setErrMsg(extractApiError(error, language).message);
        return;
      }
      setOkMsg(data.email);
      if (user && user.email.toLowerCase() === data.email.toLowerCase()) {
        const me = await apiClient.GET("/api/v1/users/me");
        setUser(
          me.data ?? {
            ...user,
            email_verified: true,
            email_verified_at: new Date().toISOString(),
          },
        );
      }
    } finally {
      setBusy(false);
    }
  }

  async function handleResend() {
    if (!email.trim() || busy) return;
    setBusy(true);
    setErrMsg(null);
    setOkMsg(null);
    try {
      const { data, error } = await apiClient.POST("/api/v1/auth/resend-verification", {
        body: { email: email.trim() },
      });
      if (error || !data) {
        setErrMsg(extractApiError(error, language).message);
        return;
      }
      setOkMsg(data.message);
    } finally {
      setBusy(false);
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
        <Text className="text-base font-bold text-fg">{ui.auth.verifyEmailTitle}</Text>

        {errMsg ? (
          <View className="flex-row items-start gap-2 rounded-xl border border-rose-500/35 bg-rose-500/10 p-3">
            <AlertCircle size={16} color="#f43f5e" />
            <Text className="flex-1 text-xs text-rose-600 dark:text-rose-300">{errMsg}</Text>
          </View>
        ) : null}

        {okMsg ? (
          <View className="flex-row items-start gap-2 rounded-xl border border-emerald-500/35 bg-emerald-500/10 p-3">
            <CheckCircle2 size={16} color="#10b981" />
            <Text className="flex-1 text-xs text-emerald-700 dark:text-emerald-300">{okMsg}</Text>
          </View>
        ) : null}

        <View>
          <FieldLabel>{ui.auth.verifyTokenLabel}</FieldLabel>
          <Input value={token} onChangeText={setToken} autoCapitalize="none" />
        </View>
        <Button loading={busy} disabled={!token.trim()} onPress={() => void handleVerify()}>
          {ui.auth.verifyEmailBtn}
        </Button>

        <View className="mt-2 gap-2 border-t border-line pt-3">
          <FieldLabel>{ui.auth.email}</FieldLabel>
          <Input
            value={email}
            onChangeText={setEmail}
            keyboardType="email-address"
            autoCapitalize="none"
          />
          <Button variant="secondary" disabled={!email.trim() || busy} onPress={() => void handleResend()}>
            {ui.auth.resendVerificationBtn}
          </Button>
        </View>
      </Card>
    </ScrollView>
  );
}
