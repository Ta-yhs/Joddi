import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useRef,
  useState,
  type ReactNode,
} from "react";
import { AppState, type AppStateStatus } from "react-native";
import * as LocalAuthentication from "expo-local-authentication";
import * as SecureStore from "expo-secure-store";

const BIOMETRIC_ENABLED_KEY = "joddi.biometric_enabled";

export interface PrivacyContextValue {
  hidden: boolean;
  toggleHidden: () => void;
  maskValue: (formatted: string) => string;
  biometricSupported: boolean;
  biometricEnabled: boolean;
  isBackgroundCovered: boolean;
  isLocked: boolean;
  setBiometricEnabled: (enabled: boolean) => Promise<{ ok: boolean; reason?: string }>;
  unlock: () => Promise<boolean>;
  resetLockForLogout: () => Promise<void>;
}

const PrivacyContext = createContext<PrivacyContextValue | null>(null);

interface BiometricSupportCheck {
  checked: boolean;
  supported: boolean;
}

async function checkBiometricSupport(): Promise<BiometricSupportCheck> {
  try {
    const hasHardware = await LocalAuthentication.hasHardwareAsync();
    if (!hasHardware) return { checked: true, supported: false };
    const enrolled = await LocalAuthentication.isEnrolledAsync();
    return { checked: true, supported: enrolled };
  } catch {
    return { checked: false, supported: false };
  }
}

export function PrivacyProvider({
  children,
  isAuthenticated = false,
  isAuthLoading = false,
}: {
  children: ReactNode;
  isAuthenticated?: boolean;
  isAuthLoading?: boolean;
}) {
  const [hidden, setHidden] = useState(false);
  const [biometricSupported, setBiometricSupported] = useState(false);
  const [biometricEnabled, setBiometricEnabledState] = useState(false);
  const [prefsLoaded, setPrefsLoaded] = useState(false);
  const [isBackgroundCovered, setIsBackgroundCovered] = useState(
    () => AppState.currentState === "inactive" || AppState.currentState === "background",
  );
  const [isLocked, setIsLocked] = useState(false);

  const wentToBackgroundRef = useRef(false);
  const coldStartCheckedRef = useRef(false);
  const unlockInFlightRef = useRef(false);
  const prevAuthRef = useRef(isAuthenticated);

  useEffect(() => {
    let active = true;
    (async () => {
      try {
        const [supportCheck, stored] = await Promise.all([
          checkBiometricSupport(),
          SecureStore.getItemAsync(BIOMETRIC_ENABLED_KEY),
        ]);
        if (!active) return;
        const supported = supportCheck.checked ? supportCheck.supported : stored === "true";
        setBiometricSupported(supported);
        setBiometricEnabledState(supported && stored === "true");
      } catch {
        if (!active) return;
        setBiometricSupported(false);
        setBiometricEnabledState(false);
      } finally {
        if (active) setPrefsLoaded(true);
      }
    })();
    return () => {
      active = false;
    };
  }, []);

  // Lock on cold launch only when an existing session is restored with biometrics enabled.
  useEffect(() => {
    if (!prefsLoaded || isAuthLoading || coldStartCheckedRef.current) return;
    coldStartCheckedRef.current = true;
    if (isAuthenticated && biometricEnabled) {
      setIsLocked(true);
    }
  }, [prefsLoaded, isAuthLoading, isAuthenticated, biometricEnabled]);

  const resetLockForLogout = useCallback(async () => {
    wentToBackgroundRef.current = false;
    setIsLocked(false);
    setBiometricEnabledState(false);
    try {
      await SecureStore.deleteItemAsync(BIOMETRIC_ENABLED_KEY);
    } catch {
      /* ignore SecureStore cleanup failure */
    }
  }, []);

  // Automatically clear lock and biometric enrollment preference when user signs out.
  useEffect(() => {
    if (prevAuthRef.current && !isAuthenticated) {
      void resetLockForLogout();
    }
    prevAuthRef.current = isAuthenticated;
  }, [isAuthenticated, resetLockForLogout]);

  useEffect(() => {
    const subscription = AppState.addEventListener("change", (nextState: AppStateStatus) => {
      if (nextState === "background") {
        wentToBackgroundRef.current = true;
        setIsBackgroundCovered(true);
        return;
      }
      if (nextState === "inactive") {
        if (!unlockInFlightRef.current) {
          setIsBackgroundCovered(true);
        }
        return;
      }
      // Returning to active state
      setIsBackgroundCovered(false);
      if (wentToBackgroundRef.current && biometricEnabled && isAuthenticated) {
        setIsLocked(true);
      }
      wentToBackgroundRef.current = false;
    });

    return () => {
      subscription.remove();
    };
  }, [biometricEnabled, isAuthenticated]);

  const setBiometricEnabled = useCallback(
    async (enabled: boolean): Promise<{ ok: boolean; reason?: string }> => {
      const supportCheck = await checkBiometricSupport();
      if (!supportCheck.checked) {
        return { ok: false, reason: "unavailable" };
      }
      const supported = supportCheck.supported;
      setBiometricSupported(supported);

      if (enabled) {
        if (!supported) {
          return { ok: false, reason: "unavailable" };
        }
        const authResult = await LocalAuthentication.authenticateAsync({
          promptMessage: "Verify biometrics to enable unlock",
          disableDeviceFallback: false,
        });
        if (!authResult.success) {
          return { ok: false, reason: "cancelled" };
        }
        await SecureStore.setItemAsync(BIOMETRIC_ENABLED_KEY, "true");
        setBiometricEnabledState(true);
        setIsLocked(false);
        return { ok: true };
      }

      if (supported) {
        const authResult = await LocalAuthentication.authenticateAsync({
          promptMessage: "Verify biometrics to disable unlock",
          disableDeviceFallback: false,
        });
        if (!authResult.success) {
          return { ok: false, reason: "cancelled" };
        }
      }

      await SecureStore.deleteItemAsync(BIOMETRIC_ENABLED_KEY);
      setBiometricEnabledState(false);
      setIsLocked(false);
      return { ok: true };
    },
    [],
  );

  const unlock = useCallback(async (): Promise<boolean> => {
    if (unlockInFlightRef.current) return false;
    unlockInFlightRef.current = true;
    try {
      const supportCheck = await checkBiometricSupport();
      if (!supportCheck.checked) {
        // Fail closed when hardware/enrollment check errors out
        return false;
      }
      setBiometricSupported(supportCheck.supported);
      if (!supportCheck.supported) {
        // Fallback only when OS definitively confirms biometrics are not enrolled
        setBiometricEnabledState(false);
        setIsLocked(false);
        await SecureStore.deleteItemAsync(BIOMETRIC_ENABLED_KEY);
        return true;
      }

      const result = await LocalAuthentication.authenticateAsync({
        promptMessage: "Unlock Joddi Lite",
        disableDeviceFallback: false,
      });
      if (result.success) {
        setIsLocked(false);
        return true;
      }
      return false;
    } catch {
      return false;
    } finally {
      unlockInFlightRef.current = false;
    }
  }, []);

  const value = useMemo<PrivacyContextValue>(
    () => ({
      hidden,
      toggleHidden: () => setHidden((prev) => !prev),
      maskValue: (formatted: string) => (hidden ? "••••••" : formatted),
      biometricSupported,
      biometricEnabled,
      isBackgroundCovered,
      isLocked,
      setBiometricEnabled,
      unlock,
      resetLockForLogout,
    }),
    [
      hidden,
      biometricSupported,
      biometricEnabled,
      isBackgroundCovered,
      isLocked,
      setBiometricEnabled,
      unlock,
      resetLockForLogout,
    ],
  );

  return <PrivacyContext.Provider value={value}>{children}</PrivacyContext.Provider>;
}

export function usePrivacy(): PrivacyContextValue {
  const ctx = useContext(PrivacyContext);
  if (!ctx) throw new Error("usePrivacy must be used within PrivacyProvider");
  return ctx;
}
