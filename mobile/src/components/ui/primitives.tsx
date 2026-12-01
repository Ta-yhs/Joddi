import { createContext, useContext, type ReactNode } from "react";
import {
  ActivityIndicator,
  Modal,
  Pressable,
  Text as RNText,
  TextInput,
  View,
  type PressableProps,
  type TextInputProps,
  type TextProps,
  type ViewProps,
} from "react-native";
import * as Slot from "@rn-primitives/slot";
import { cva, type VariantProps } from "class-variance-authority";
import { clsx, type ClassValue } from "clsx";
import { twMerge } from "tailwind-merge";

export function cn(...inputs: ClassValue[]) {
  return twMerge(clsx(inputs));
}

export const TextClassContext = createContext<string | undefined>(undefined);

export function Text({
  className,
  asChild = false,
  ...props
}: TextProps & { asChild?: boolean }) {
  const inherited = useContext(TextClassContext);
  const Component = asChild ? Slot.Text : RNText;
  return <Component className={cn("text-fg", inherited, className)} {...props} />;
}

const buttonVariants = cva(
  "flex-row items-center justify-center gap-2 rounded-xl px-4 py-3 active:opacity-85",
  {
    variants: {
      variant: {
        primary: "bg-accent",
        secondary: "border border-line bg-elevated",
        ghost: "bg-transparent",
        danger: "bg-rose-600",
        ai: "bg-ai",
      },
      size: {
        sm: "px-3 py-2 rounded-lg",
        md: "px-4 py-3",
        lg: "px-5 py-3.5",
      },
    },
    defaultVariants: {
      variant: "primary",
      size: "md",
    },
  },
);

const buttonTextVariants = cva("text-sm font-semibold", {
  variants: {
    variant: {
      primary: "text-accent-fg",
      secondary: "text-fg",
      ghost: "text-fg",
      danger: "text-white",
      ai: "text-ai-fg",
    },
    size: {
      sm: "text-xs",
      md: "text-sm",
      lg: "text-base",
    },
  },
  defaultVariants: {
    variant: "primary",
    size: "md",
  },
});

export interface ButtonProps
  extends Omit<PressableProps, "children">,
    VariantProps<typeof buttonVariants> {
  className?: string;
  loading?: boolean;
  children: ReactNode;
}

export function Button({
  variant,
  size,
  className,
  disabled,
  loading,
  children,
  ...props
}: ButtonProps) {
  const isDisabled = Boolean(disabled || loading);
  return (
    <TextClassContext.Provider value={buttonTextVariants({ variant, size })}>
      <Pressable
        accessibilityRole="button"
        accessibilityState={{ disabled: isDisabled, busy: Boolean(loading) }}
        disabled={isDisabled}
        className={cn(
          buttonVariants({ variant, size }),
          isDisabled && "opacity-50",
          className,
        )}
        {...props}
      >
        {loading ? (
          <ActivityIndicator
            size="small"
            color={variant === "ai" ? "#090c12" : variant === "secondary" || variant === "ghost" ? "#64748b" : "#ffffff"}
          />
        ) : null}
        {typeof children === "string" ? <Text>{children}</Text> : children}
      </Pressable>
    </TextClassContext.Provider>
  );
}

export function Card({ className, ...props }: ViewProps) {
  return (
    <View
      className={cn("rounded-2xl border border-line bg-surface p-4", className)}
      {...props}
    />
  );
}

const badgeVariants = cva("self-start rounded-full px-2.5 py-0.5 border", {
  variants: {
    variant: {
      credit: "border-emerald-500/30 bg-emerald-500/15",
      debit: "border-rose-500/30 bg-rose-500/15",
      warn: "border-amber-500/30 bg-amber-500/15",
      info: "border-sky-500/30 bg-sky-500/15",
      neutral: "border-line bg-elevated",
      ai: "border-lime-500/35 bg-ai/20",
    },
  },
  defaultVariants: { variant: "neutral" },
});

const badgeTextVariants = cva("text-[11px] font-semibold", {
  variants: {
    variant: {
      credit: "text-emerald-600 dark:text-emerald-300",
      debit: "text-rose-600 dark:text-rose-300",
      warn: "text-amber-600 dark:text-amber-300",
      info: "text-sky-600 dark:text-sky-300",
      neutral: "text-muted",
      ai: "text-lime-700 dark:text-lime-300",
    },
  },
  defaultVariants: { variant: "neutral" },
});

export function Badge({
  variant,
  className,
  children,
}: {
  variant?: VariantProps<typeof badgeVariants>["variant"];
  className?: string;
  children: ReactNode;
}) {
  return (
    <View className={cn(badgeVariants({ variant }), className)}>
      <Text className={badgeTextVariants({ variant })}>{children}</Text>
    </View>
  );
}

export function FieldLabel({ children, className }: { children: ReactNode; className?: string }) {
  return <Text className={cn("mb-1.5 text-xs font-semibold text-muted", className)}>{children}</Text>;
}

export function Input({
  className,
  hasError,
  ...props
}: TextInputProps & { hasError?: boolean }) {
  return (
    <TextInput
      placeholderTextColor="#64748b"
      className={cn(
        "rounded-xl border border-line bg-elevated px-3.5 py-3 text-sm text-fg",
        hasError && "border-rose-500",
        className,
      )}
      {...props}
    />
  );
}

export function EmptyState({
  icon,
  title,
  description,
  action,
}: {
  icon?: ReactNode;
  title: string;
  description?: string;
  action?: ReactNode;
}) {
  return (
    <Card className="items-center py-8">
      {icon ? (
        <View className="mb-3 h-11 w-11 items-center justify-center rounded-2xl bg-elevated">
          {icon}
        </View>
      ) : null}
      <Text className="text-center text-sm font-bold text-fg">{title}</Text>
      {description ? (
        <Text className="mt-1 text-center text-xs text-muted">{description}</Text>
      ) : null}
      {action ? <View className="mt-4">{action}</View> : null}
    </Card>
  );
}

export function SheetModal({
  visible,
  onClose,
  title,
  children,
}: {
  visible: boolean;
  onClose: () => void;
  title: string;
  children: ReactNode;
}) {
  return (
    <Modal visible={visible} transparent animationType="slide" onRequestClose={onClose}>
      <Pressable className="flex-1 justify-end bg-black/60" onPress={onClose}>
        <Pressable
          className="max-h-[85%] rounded-t-3xl border-t border-line bg-surface p-5"
          onPress={(e) => e.stopPropagation()}
        >
          <View className="mb-4 flex-row items-center justify-between">
            <Text className="text-base font-bold text-fg">{title}</Text>
            <Pressable onPress={onClose} accessibilityRole="button" className="rounded-lg px-2 py-1">
              <Text className="text-sm font-semibold text-muted">✕</Text>
            </Pressable>
          </View>
          {children}
        </Pressable>
      </Pressable>
    </Modal>
  );
}
