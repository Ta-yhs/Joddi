import { createContext, useContext, useMemo, useState, type ReactNode } from "react";

interface PrivacyContextValue {
  hidden: boolean;
  toggleHidden: () => void;
  maskValue: (formatted: string) => string;
}

const PrivacyContext = createContext<PrivacyContextValue | null>(null);

export function PrivacyProvider({ children }: { children: ReactNode }) {
  const [hidden, setHidden] = useState(false);

  const value = useMemo<PrivacyContextValue>(
    () => ({
      hidden,
      toggleHidden: () => setHidden((prev) => !prev),
      maskValue: (formatted: string) => (hidden ? "••••••" : formatted),
    }),
    [hidden],
  );

  return <PrivacyContext.Provider value={value}>{children}</PrivacyContext.Provider>;
}

export function usePrivacy(): PrivacyContextValue {
  const ctx = useContext(PrivacyContext);
  if (!ctx) throw new Error("usePrivacy must be used within PrivacyProvider");
  return ctx;
}
