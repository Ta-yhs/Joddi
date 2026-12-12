import { createContext, useCallback, useContext, useEffect, useMemo, useState, type ReactNode } from "react";

interface PrivacyContextValue {
  hidden: boolean;
  toggleHidden: () => void;
  maskValue: (formatted: string) => string;
}

const STORAGE_KEY = "joddi-privacy-hide-balances";

const PrivacyContext = createContext<PrivacyContextValue | null>(null);

function readInitialHidden(): boolean {
  try {
    return localStorage.getItem(STORAGE_KEY) === "true";
  } catch {
    return false;
  }
}

export function PrivacyProvider({ children }: { children: ReactNode }) {
  const [hidden, setHiddenState] = useState<boolean>(readInitialHidden);

  useEffect(() => {
    try {
      localStorage.setItem(STORAGE_KEY, String(hidden));
    } catch {
      /* ignore */
    }
  }, [hidden]);

  const toggleHidden = useCallback(() => setHiddenState((prev) => !prev), []);
  const maskValue = useCallback((formatted: string) => (hidden ? "••••••" : formatted), [hidden]);

  const value = useMemo(
    () => ({ hidden, toggleHidden, maskValue }),
    [hidden, toggleHidden, maskValue],
  );
  return <PrivacyContext.Provider value={value}>{children}</PrivacyContext.Provider>;
}

// eslint-disable-next-line react-refresh/only-export-components
export function usePrivacy(): PrivacyContextValue {
  const ctx = useContext(PrivacyContext);
  if (!ctx) throw new Error("usePrivacy must be used within PrivacyProvider");
  return ctx;
}
