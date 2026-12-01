import React from "react";
import { View } from "react-native";

jest.mock("expo-secure-store", () => {
  const memory = new Map<string, string>();
  return {
    getItemAsync: jest.fn(async (key: string) => memory.get(key) ?? null),
    setItemAsync: jest.fn(async (key: string, value: string) => {
      memory.set(key, value);
    }),
    deleteItemAsync: jest.fn(async (key: string) => {
      memory.delete(key);
    }),
    __resetMockStore: () => memory.clear(),
  };
});

jest.mock("expo-crypto", () => {
  let counter = 0;
  return {
    randomUUID: jest.fn(() => {
      counter += 1;
      return `00000000-0000-4000-8000-${String(counter).padStart(12, "0")}`;
    }),
    __resetUuidCounter: () => {
      counter = 0;
    },
  };
});

jest.mock("expo-clipboard", () => ({
  setStringAsync: jest.fn(async () => true),
}));

const mockReact = React;
const mockView = View;

jest.mock("expo-linear-gradient", () => ({
  LinearGradient: ({ children, ...props }: { children?: React.ReactNode }) =>
    mockReact.createElement(mockView, props, children),
}));

jest.mock("react-native-safe-area-context", () => {
  const inset = { top: 0, right: 0, bottom: 0, left: 0 };
  return {
    SafeAreaProvider: ({ children }: { children: React.ReactNode }) =>
      mockReact.createElement(mockView, null, children),
    SafeAreaView: ({ children, ...props }: { children?: React.ReactNode }) =>
      mockReact.createElement(mockView, props, children),
    useSafeAreaInsets: () => inset,
  };
});

jest.mock("lucide-react-native", () =>
  new Proxy(
    {},
    {
      get: (_target, prop: string) => {
        if (prop === "__esModule") return true;
        return (props: Record<string, unknown>) => mockReact.createElement(mockView, props);
      },
    },
  ),
);
