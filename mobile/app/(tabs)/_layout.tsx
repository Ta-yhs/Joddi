import { Pressable, View } from "react-native";
import { Tabs, useRouter } from "expo-router";
import {
  ArrowLeftRight,
  Clock,
  Eye,
  EyeOff,
  LayoutDashboard,
  Sparkles,
  User,
  Wallet,
} from "lucide-react-native";
import { Text } from "@/components/ui/primitives";
import { useI18n } from "@/contexts/I18nContext";
import { usePrivacy } from "@/contexts/PrivacyContext";
import { useTheme } from "@/contexts/ThemeContext";

export default function TabsLayout() {
  const { language, toggleLanguage, ui } = useI18n();
  const { hidden, toggleHidden } = usePrivacy();
  const { isDark } = useTheme();
  const router = useRouter();

  const tabBarBg = isDark ? "#121620" : "#ffffff";
  const borderColor = isDark ? "#232a3b" : "#e2e8f0";
  const activeColor = isDark ? "#60a5fa" : "#0f172a";
  const inactiveColor = isDark ? "#8b95a8" : "#64748b";

  return (
    <Tabs
      screenOptions={{
        headerStyle: { backgroundColor: tabBarBg },
        headerTintColor: isDark ? "#f3f6fc" : "#0f172a",
        headerShadowVisible: false,
        tabBarStyle: {
          backgroundColor: tabBarBg,
          borderTopColor: borderColor,
          height: 62,
          paddingBottom: 8,
          paddingTop: 6,
        },
        tabBarActiveTintColor: activeColor,
        tabBarInactiveTintColor: inactiveColor,
        tabBarLabelStyle: { fontSize: 11, fontWeight: "600" },
        headerRight: () => (
          <View className="mr-3 flex-row items-center gap-2">
            <Pressable
              onPress={toggleHidden}
              accessibilityRole="button"
              accessibilityLabel={hidden ? ui.profile.showBalances : ui.profile.hideBalances}
              className="h-8 w-8 items-center justify-center rounded-lg border border-line bg-elevated"
            >
              {hidden ? <EyeOff size={15} color={inactiveColor} /> : <Eye size={15} color={inactiveColor} />}
            </Pressable>
            <Pressable
              onPress={toggleLanguage}
              accessibilityRole="button"
              className="rounded-lg border border-line bg-elevated px-2.5 py-1.5"
            >
              <Text className="text-[11px] font-bold text-fg">{language.toUpperCase()}</Text>
            </Pressable>
            <Pressable
              onPress={() => router.push("/profile")}
              accessibilityRole="button"
              accessibilityLabel={ui.nav.profile}
              className="h-8 w-8 items-center justify-center rounded-lg border border-line bg-elevated"
            >
              <User size={15} color={inactiveColor} />
            </Pressable>
          </View>
        ),
      }}
    >
      <Tabs.Screen
        name="index"
        options={{
          title: ui.nav.dashboard,
          tabBarIcon: ({ color, size }) => <LayoutDashboard size={size} color={color} />,
        }}
      />
      <Tabs.Screen
        name="accounts"
        options={{
          title: ui.nav.accounts,
          tabBarIcon: ({ color, size }) => <Wallet size={size} color={color} />,
        }}
      />
      <Tabs.Screen
        name="transact"
        options={{
          title: ui.nav.transact,
          tabBarIcon: ({ color, size }) => <ArrowLeftRight size={size} color={color} />,
        }}
      />
      <Tabs.Screen
        name="history"
        options={{
          title: ui.nav.history,
          tabBarIcon: ({ color, size }) => <Clock size={size} color={color} />,
        }}
      />
      <Tabs.Screen
        name="copilot"
        options={{
          title: ui.nav.copilot,
          tabBarIcon: ({ color, size }) => <Sparkles size={size} color={color} />,
        }}
      />
    </Tabs>
  );
}
