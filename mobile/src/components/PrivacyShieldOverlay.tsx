import { useEffect, useRef, useState } from "react";
import { Modal, StyleSheet, View } from "react-native";
import { Fingerprint, Lock, Shield } from "lucide-react-native";
import { Button, Card, Text } from "@/components/ui/primitives";
import { useAuth } from "@/contexts/AuthContext";
import { useI18n } from "@/contexts/I18nContext";
import { usePrivacy } from "@/contexts/PrivacyContext";

export function PrivacyShieldOverlay() {
  const { user, logout } = useAuth();
  const { shared, ui } = useI18n();
  const { isBackgroundCovered, isLocked, unlock, resetLockForLogout } = usePrivacy();

  const [unlocking, setUnlocking] = useState(false);
  const [failed, setFailed] = useState(false);
  const autoPromptedRef = useRef(false);

  const showLockScreen = Boolean(user && isLocked && !isBackgroundCovered);

  useEffect(() => {
    if (!showLockScreen) {
      autoPromptedRef.current = false;
      setFailed(false);
      return;
    }
    if (autoPromptedRef.current) return;
    autoPromptedRef.current = true;
    void (async () => {
      setUnlocking(true);
      const ok = await unlock();
      setUnlocking(false);
      if (!ok) setFailed(true);
    })();
  }, [showLockScreen, unlock]);

  if (!isBackgroundCovered && !showLockScreen) {
    return null;
  }

  async function handleUnlockPress() {
    if (unlocking) return;
    setUnlocking(true);
    setFailed(false);
    const ok = await unlock();
    setUnlocking(false);
    if (!ok) setFailed(true);
  }

  async function handleSignOut() {
    await resetLockForLogout();
    await logout();
  }

  return (
    <Modal
      visible={isBackgroundCovered || showLockScreen}
      transparent
      animationType="none"
      statusBarTranslucent
      presentationStyle="overFullScreen"
    >
      <View
        testID={isBackgroundCovered ? "privacy-background-shield" : "biometric-lock-screen"}
        style={[StyleSheet.absoluteFillObject, { zIndex: 999 }]}
        className="items-center justify-center bg-canvas px-6"
      >
      {isBackgroundCovered ? (
        <View className="items-center gap-3">
          <View className="h-16 w-16 items-center justify-center rounded-3xl bg-accent/15">
            <Shield size={32} color="#3b82f6" />
          </View>
          <Text className="text-lg font-extrabold text-fg">{shared.common.appName}</Text>
          <Text className="text-center text-xs font-semibold text-muted">
            {ui.profile.privacyShieldTitle}
          </Text>
          <Text className="max-w-xs text-center text-[11px] text-muted">
            {ui.profile.privacyShieldSubtitle}
          </Text>
        </View>
      ) : (
        <Card className="w-full max-w-sm items-center gap-4 p-6">
          <View className="h-14 w-14 items-center justify-center rounded-2xl bg-accent/15">
            <Lock size={26} color="#3b82f6" />
          </View>

          <View className="items-center gap-1">
            <Text className="text-lg font-bold text-fg">{ui.profile.unlockTitle}</Text>
            {user ? (
              <Text className="text-xs font-semibold text-muted">{user.display_name}</Text>
            ) : null}
            <Text className="mt-1 text-center text-xs text-muted">{ui.profile.unlockSubtitle}</Text>
          </View>

          {failed ? (
            <Text testID="biometric-unlock-error" className="text-center text-xs text-rose-500">
              {ui.profile.unlockFailed}
            </Text>
          ) : null}

          <View className="w-full gap-2">
            <Button
              testID="biometric-unlock-btn"
              loading={unlocking}
              onPress={() => void handleUnlockPress()}
            >
              <Fingerprint size={16} color="#ffffff" />
              <Text>{unlocking ? ui.profile.unlocking : ui.profile.unlockBtn}</Text>
            </Button>

            <Button
              testID="biometric-logout-btn"
              variant="ghost"
              size="sm"
              onPress={() => void handleSignOut()}
            >
              {ui.profile.signOutFallback}
            </Button>
          </View>
        </Card>
      )}
      </View>
    </Modal>
  );
}
