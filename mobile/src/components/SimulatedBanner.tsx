import { View } from "react-native";
import { ShieldAlert } from "lucide-react-native";
import { Text } from "@/components/ui/primitives";
import { useI18n } from "@/contexts/I18nContext";

export function SimulatedBanner({ compact = false }: { compact?: boolean }) {
  const { shared } = useI18n();

  return (
    <View
      testID="simulated-banner"
      accessibilityRole="text"
      className={
        compact
          ? "flex-row items-center justify-center gap-1.5 rounded-lg border border-amber-500/35 bg-amber-500/15 px-3 py-1.5"
          : "flex-row items-center justify-center gap-1.5 border-b border-amber-500/30 bg-amber-500/15 px-3 py-1.5"
      }
    >
      <ShieldAlert size={13} color="#f59e0b" />
      <Text className="text-[11px] font-semibold text-amber-600 dark:text-amber-300">
        {shared.common.simulatedBanner}
      </Text>
    </View>
  );
}
