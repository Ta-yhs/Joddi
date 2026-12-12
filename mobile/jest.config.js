module.exports = {
  preset: "jest-expo",
  setupFilesAfterEnv: ["<rootDir>/jest.setup.ts"],
  testMatch: ["<rootDir>/__tests__/**/*.test.{ts,tsx}"],
  moduleNameMapper: {
    "^react$": "<rootDir>/node_modules/react",
    "^react/(.*)$": "<rootDir>/node_modules/react/$1",
    "^react-test-renderer$": "<rootDir>/node_modules/react-test-renderer",
    "^react-test-renderer/(.*)$": "<rootDir>/node_modules/react-test-renderer/$1",
    "^@/(.*)$": "<rootDir>/src/$1",
    "^@joddi/shared$": "<rootDir>/../packages/shared/src/index.ts",
    "^@joddi/shared/(.*)$": "<rootDir>/../packages/shared/src/$1",
    "^(\\.{1,2}/.*)\\.ts$": "$1",
  },
  transformIgnorePatterns: [
    "node_modules/(?!((jest-)?react-native|@react-native(-community)?)|expo(nent)?|@expo(nent)?/.*|@expo-google-fonts/.*|react-navigation|@react-navigation/.*|@rn-primitives/.*|nativewind|react-native-css-interop|lucide-react-native|openapi-fetch|@joddi/shared)",
  ],
};
