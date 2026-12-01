import { Linking, View } from "react-native";
import { ExternalLink, LogOut, ShieldCheck } from "lucide-react-native";
import { Badge, Button, Card, Text } from "@/components/ui/primitives";
import { WEB_CONSOLE_URL } from "@/config/env";
import { useAuth } from "@/contexts/AuthContext";
import { useI18n } from "@/contexts/I18nContext";

export default function AdminBlockedScreen() {
  const { user, logout } = useAuth();
  const { shared, ui } = useI18n();

  return (
    <View className="flex-1 justify-center bg-canvas p-5">
      <Card className="items-center gap-4 p-6">
        <View className="h-14 w-14 items-center justify-center rounded-2xl bg-amber-500/15">
          <ShieldCheck size={28} color="#f59e0b" />
        </View>

        <Badge variant="warn">ADMIN</Badge>

        <Text testID="admin-blocked-title" className="text-center text-lg font-extrabold text-fg">
          {shared.auth.adminWebOnlyTitle}
        </Text>

        <Text testID="admin-blocked-body" className="text-center text-sm leading-5 text-muted">
          {shared.auth.adminWebOnlyBody}
        </Text>

        {user ? (
          <View className="w-full rounded-xl border border-line bg-elevated px-3.5 py-2.5">
            <Text className="text-center text-xs text-muted">
              {ui.auth.signedInAs}: <Text className="font-semibold text-fg">{user.email}</Text>
            </Text>
          </View>
        ) : null}

        <View className="mt-2 w-full gap-2.5">
          <Button
            testID="open-web-console-btn"
            onPress={() => {
              void Linking.openURL(WEB_CONSOLE_URL);
            }}
          >
            <ExternalLink size={16} color="#ffffff" />
            <Text>{ui.auth.openWebConsole}</Text>
          </Button>

          <Button testID="admin-sign-out-btn" variant="danger" onPress={() => void logout()}>
            <LogOut size={16} color="#ffffff" />
            <Text>{shared.auth.logout}</Text>
          </Button>
        </View>
      </Card>
    </View>
  );
}
