import React from "react";
import { AppState, Text as RNText, View, type AppStateStatus } from "react-native";
import { act, fireEvent, render, waitFor } from "@testing-library/react-native";
import * as LocalAuthentication from "expo-local-authentication";
import * as SecureStore from "expo-secure-store";
import { PrivacyShieldOverlay } from "@/components/PrivacyShieldOverlay";
import { I18nProvider } from "@/contexts/I18nContext";
import { PrivacyProvider, usePrivacy } from "@/contexts/PrivacyContext";

const mockLogout = jest.fn(async () => undefined);
let mockAuthUser: {
  id: string;
  email: string;
  display_name: string;
  role: "CUSTOMER" | "ADMIN";
  preferred_language: "en" | "th";
  timezone: string;
  status: "ACTIVE" | "SUSPENDED";
  created_at: string;
} | null = {
  id: "user-1",
  email: "somchai@joddi.demo",
  display_name: "Somchai Prasert",
  role: "CUSTOMER",
  preferred_language: "en",
  timezone: "Asia/Vientiane",
  status: "ACTIVE",
  created_at: "2026-01-01T00:00:00Z",
};

jest.mock("@/contexts/AuthContext", () => ({
  useAuth: () => ({
    user: mockAuthUser,
    isLoading: false,
    logout: mockLogout,
  }),
}));

function PrivacyHarness() {
  const {
    hidden,
    toggleHidden,
    maskValue,
    biometricSupported,
    biometricEnabled,
    isBackgroundCovered,
    isLocked,
    setBiometricEnabled,
    unlock,
  } = usePrivacy();

  return (
    <View>
      <RNText testID="masked-val">{maskValue("฿1,250.00")}</RNText>
      <RNText testID="hidden-flag">{String(hidden)}</RNText>
      <RNText testID="bio-supported">{String(biometricSupported)}</RNText>
      <RNText testID="bio-enabled">{String(biometricEnabled)}</RNText>
      <RNText testID="bg-covered">{String(isBackgroundCovered)}</RNText>
      <RNText testID="locked-flag">{String(isLocked)}</RNText>
      <RNText testID="toggle-hidden" onPress={toggleHidden}>
        toggle
      </RNText>
      <RNText testID="enable-bio" onPress={() => void setBiometricEnabled(true)}>
        enable
      </RNText>
      <RNText testID="disable-bio" onPress={() => void setBiometricEnabled(false)}>
        disable
      </RNText>
      <RNText testID="manual-unlock" onPress={() => void unlock()}>
        unlock
      </RNText>
    </View>
  );
}

describe("PrivacyContext biometric unlock and AppState privacy shield", () => {
  let appStateListeners: Array<(state: AppStateStatus) => void>;

  beforeEach(() => {
    jest.clearAllMocks();
    (SecureStore as unknown as { __resetMockStore: () => void }).__resetMockStore();
    mockAuthUser = {
      id: "user-1",
      email: "somchai@joddi.demo",
      display_name: "Somchai Prasert",
      role: "CUSTOMER",
      preferred_language: "en",
      timezone: "Asia/Vientiane",
      status: "ACTIVE",
      created_at: "2026-01-01T00:00:00Z",
    };
    (LocalAuthentication.hasHardwareAsync as jest.Mock).mockResolvedValue(true);
    (LocalAuthentication.isEnrolledAsync as jest.Mock).mockResolvedValue(true);
    (LocalAuthentication.authenticateAsync as jest.Mock).mockResolvedValue({ success: true });

    appStateListeners = [];
    jest.spyOn(AppState, "addEventListener").mockImplementation((_event, handler) => {
      appStateListeners.push(handler as (state: AppStateStatus) => void);
      return {
        remove: () => {
          appStateListeners = appStateListeners.filter((h) => h !== handler);
        },
      } as never;
    });
  });

  afterEach(() => {
    jest.restoreAllMocks();
  });

  function emitAppState(next: AppStateStatus) {
    act(() => {
      for (const listener of appStateListeners) {
        listener(next);
      }
    });
  }

  it("masks balances and covers screen immediately when AppState becomes inactive/background", async () => {
    const { getByTestId, queryByTestId } = render(
      <I18nProvider initialLanguage="en">
        <PrivacyProvider isAuthenticated={true} isAuthLoading={false}>
          <PrivacyHarness />
          <PrivacyShieldOverlay />
        </PrivacyProvider>
      </I18nProvider>,
    );

    await waitFor(() => expect(getByTestId("bio-supported").props.children).toBe("true"));
    expect(getByTestId("masked-val").props.children).toBe("฿1,250.00");

    fireEvent.press(getByTestId("toggle-hidden"));
    expect(getByTestId("masked-val").props.children).toBe("••••••");

    // App goes inactive -> background shield renders
    emitAppState("inactive");
    expect(getByTestId("bg-covered").props.children).toBe("true");
    expect(getByTestId("privacy-background-shield")).toBeTruthy();

    // Returning from inactive without background does not lock
    emitAppState("active");
    expect(getByTestId("bg-covered").props.children).toBe("false");
    expect(queryByTestId("privacy-background-shield")).toBeNull();
    expect(getByTestId("locked-flag").props.children).toBe("false");
  });

  it("requires live biometric confirmation to enable and locks upon returning from background", async () => {
    (LocalAuthentication.authenticateAsync as jest.Mock)
      .mockResolvedValueOnce({ success: false })
      .mockResolvedValueOnce({ success: true })
      .mockResolvedValueOnce({ success: false })
      .mockResolvedValueOnce({ success: true });

    const { getByTestId, findByTestId } = render(
      <I18nProvider initialLanguage="en">
        <PrivacyProvider isAuthenticated={true} isAuthLoading={false}>
          <PrivacyHarness />
          <PrivacyShieldOverlay />
        </PrivacyProvider>
      </I18nProvider>,
    );

    await waitFor(() => expect(getByTestId("bio-supported").props.children).toBe("true"));

    // First enable attempt fails biometric prompt -> stays disabled
    await act(async () => {
      fireEvent.press(getByTestId("enable-bio"));
    });
    expect(getByTestId("bio-enabled").props.children).toBe("false");

    // Second enable attempt succeeds -> persisted in SecureStore
    await act(async () => {
      fireEvent.press(getByTestId("enable-bio"));
    });
    await waitFor(() => expect(getByTestId("bio-enabled").props.children).toBe("true"));
    expect(await SecureStore.getItemAsync("joddi.biometric_enabled")).toBe("true");

    // App goes to background and returns -> locks and triggers prompt (3rd mock returns false)
    emitAppState("background");
    expect(getByTestId("privacy-background-shield")).toBeTruthy();

    emitAppState("active");
    await findByTestId("biometric-lock-screen");
    await findByTestId("biometric-unlock-error");
    expect(getByTestId("locked-flag").props.children).toBe("true");

    // User retries via Unlock button (4th mock returns true) -> unlocks cleanly
    await act(async () => {
      fireEvent.press(getByTestId("biometric-unlock-btn"));
    });
    await waitFor(() => expect(getByTestId("locked-flag").props.children).toBe("false"));
  });

  it("locks on cold launch when biometric preference is stored and clears state on sign-out", async () => {
    await SecureStore.setItemAsync("joddi.biometric_enabled", "true");
    (LocalAuthentication.authenticateAsync as jest.Mock).mockResolvedValue({ success: false });

    const { getByTestId, findByTestId } = render(
      <I18nProvider initialLanguage="en">
        <PrivacyProvider isAuthenticated={true} isAuthLoading={false}>
          <PrivacyHarness />
          <PrivacyShieldOverlay />
        </PrivacyProvider>
      </I18nProvider>,
    );

    await findByTestId("biometric-lock-screen");
    expect(getByTestId("locked-flag").props.children).toBe("true");

    await act(async () => {
      fireEvent.press(getByTestId("biometric-logout-btn"));
    });
    expect(mockLogout).toHaveBeenCalledTimes(1);
    expect(await SecureStore.getItemAsync("joddi.biometric_enabled")).toBeNull();
    expect(getByTestId("locked-flag").props.children).toBe("false");
  });

  it("fails closed when biometric hardware check throws during unlock and suppresses inactive flicker during Face ID", async () => {
    await SecureStore.setItemAsync("joddi.biometric_enabled", "true");
    (LocalAuthentication.hasHardwareAsync as jest.Mock)
      .mockResolvedValueOnce(true)
      .mockRejectedValueOnce(new Error("keystore busy"))
      .mockResolvedValueOnce(true);

    let resolveAuth!: (value: { success: boolean }) => void;
    (LocalAuthentication.authenticateAsync as jest.Mock).mockImplementation(
      () =>
        new Promise<{ success: boolean }>((resolve) => {
          resolveAuth = resolve;
        }),
    );

    const { getByTestId, findByTestId } = render(
      <I18nProvider initialLanguage="en">
        <PrivacyProvider isAuthenticated={true} isAuthLoading={false}>
          <PrivacyHarness />
          <PrivacyShieldOverlay />
        </PrivacyProvider>
      </I18nProvider>,
    );

    // First auto-prompt fails hardware check -> remains locked and retains key
    await findByTestId("biometric-lock-screen");
    await findByTestId("biometric-unlock-error");
    expect(getByTestId("locked-flag").props.children).toBe("true");
    expect(await SecureStore.getItemAsync("joddi.biometric_enabled")).toBe("true");

    // Trigger manual unlock: while Face ID prompt is open, OS emits inactive -> active
    await act(async () => {
      fireEvent.press(getByTestId("biometric-unlock-btn"));
    });
    emitAppState("inactive");
    expect(getByTestId("bg-covered").props.children).toBe("false");

    await act(async () => {
      resolveAuth({ success: true });
    });
    await waitFor(() => expect(getByTestId("locked-flag").props.children).toBe("false"));
  });
});
