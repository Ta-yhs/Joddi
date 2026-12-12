import "../global.css";
import { useEffect, useState } from "react";
import { ActivityIndicator, View } from "react-native";
import { Stack, useRouter, useSegments } from "expo-router";
import { StatusBar } from "expo-status-bar";
import { SafeAreaProvider, SafeAreaView } from "react-native-safe-area-context";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { PrivacyShieldOverlay } from "@/components/PrivacyShieldOverlay";
import { SimulatedBanner } from "@/components/SimulatedBanner";
import { Text } from "@/components/ui/primitives";
import { AuthProvider, useAuth } from "@/contexts/AuthContext";
import { I18nProvider, useI18n } from "@/contexts/I18nContext";
import { PrivacyProvider } from "@/contexts/PrivacyContext";
import { ThemeProvider, useTheme } from "@/contexts/ThemeContext";

function RootNavigator() {
  const { user, isLoading } = useAuth();
  const { isDark } = useTheme();
  const { shared } = useI18n();
  const segments = useSegments();
  const router = useRouter();

  useEffect(() => {
    if (isLoading) return;
    const segs = segments as readonly string[];
    const inAuthGroup = segs[0] === "(auth)";
    const currentLeaf = segs[1];

    if (!user) {
      if ((!inAuthGroup && segs[0] !== "verify-email") || currentLeaf === "admin-blocked") {
        router.replace("/(auth)/login");
      }
      return;
    }

    if (user.role === "ADMIN") {
      if (!inAuthGroup || currentLeaf !== "admin-blocked") {
        router.replace("/(auth)/admin-blocked");
      }
      return;
    }

    if (inAuthGroup) {
      router.replace("/(tabs)");
    }
  }, [user, isLoading, segments, router]);

  return (
    <SafeAreaView className="flex-1 bg-canvas" edges={["top", "left", "right"]}>
      <StatusBar style={isDark ? "light" : "dark"} />
      <SimulatedBanner />
      {isLoading ? (
        <View className="flex-1 items-center justify-center gap-3 bg-canvas">
          <ActivityIndicator size="large" color="#3b82f6" />
          <Text className="text-xs text-muted">{shared.common.loading}</Text>
        </View>
      ) : (
        <Stack screenOptions={{ headerShown: false, contentStyle: { backgroundColor: "transparent" } }}>
          <Stack.Screen name="(auth)" />
          <Stack.Screen name="(tabs)" />
          <Stack.Screen name="accounts/[id]" />
          <Stack.Screen name="transactions/[id]" />
          <Stack.Screen name="profile" />
          <Stack.Screen name="verify-email" />
        </Stack>
      )}
      <PrivacyShieldOverlay />
    </SafeAreaView>
  );
}

function AuthPrivacyBridge() {
  const { user, isLoading } = useAuth();
  return (
    <PrivacyProvider isAuthenticated={Boolean(user)} isAuthLoading={isLoading}>
      <RootNavigator />
    </PrivacyProvider>
  );
}

export default function RootLayout() {
  const [queryClient] = useState(
    () =>
      new QueryClient({
        defaultOptions: {
          queries: {
            retry: 1,
            staleTime: 15_000,
          },
        },
      }),
  );

  return (
    <SafeAreaProvider>
      <QueryClientProvider client={queryClient}>
        <ThemeProvider>
          <I18nProvider>
            <AuthProvider>
              <AuthPrivacyBridge />
            </AuthProvider>
          </I18nProvider>
        </ThemeProvider>
      </QueryClientProvider>
    </SafeAreaProvider>
  );
}
