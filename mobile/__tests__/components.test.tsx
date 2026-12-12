import React from "react";
import { Linking } from "react-native";
import { fireEvent, render, waitFor } from "@testing-library/react-native";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { SimulatedBanner } from "@/components/SimulatedBanner";
import { I18nProvider } from "@/contexts/I18nContext";
import { PrivacyProvider } from "@/contexts/PrivacyContext";
import { apiClient } from "@/api/client";
import AdminBlockedScreen from "../app/(auth)/admin-blocked";
import TransactScreen from "../app/(tabs)/transact";

const mockLogout = jest.fn(async () => undefined);
const mockPush = jest.fn();

jest.mock("expo-router", () => ({
  useRouter: () => ({ push: mockPush, replace: jest.fn(), back: jest.fn() }),
  useLocalSearchParams: () => ({ tab: "DEPOSIT" }),
}));

jest.mock("@/contexts/AuthContext", () => ({
  useAuth: () => ({
    user: {
      id: "user-1",
      email: "admin@joddi.local",
      display_name: "Admin User",
      role: "ADMIN",
      preferred_language: "en",
      timezone: "Asia/Vientiane",
      status: "ACTIVE",
      created_at: "2026-01-01T00:00:00Z",
    },
    logout: mockLogout,
  }),
}));

describe("Mobile RNTL Component Tests", () => {
  beforeEach(() => {
    jest.clearAllMocks();
  });

  it("renders persistent Simulated - no real money banner in EN and TH", () => {
    const enView = render(
      <I18nProvider initialLanguage="en">
        <SimulatedBanner />
      </I18nProvider>,
    );
    expect(enView.getByText("Simulated - no real money")).toBeTruthy();

    const thView = render(
      <I18nProvider initialLanguage="th">
        <SimulatedBanner />
      </I18nProvider>,
    );
    expect(thView.getByText("Simulated - no real money (ระบบจำลอง ไม่ใช่เงินจริง)")).toBeTruthy();
  });

  it("AdminBlockedScreen blocks ADMIN users, links to Web Console, and signs out", () => {
    const openUrlSpy = jest.spyOn(Linking, "openURL").mockResolvedValue(true);

    const { getByTestId } = render(
      <I18nProvider initialLanguage="en">
        <AdminBlockedScreen />
      </I18nProvider>,
    );

    expect(getByTestId("admin-blocked-title").props.children).toBe("Web Admin Console Required");

    fireEvent.press(getByTestId("open-web-console-btn"));
    expect(openUrlSpy).toHaveBeenCalledTimes(1);

    fireEvent.press(getByTestId("admin-sign-out-btn"));
    expect(mockLogout).toHaveBeenCalledTimes(1);

    openUrlSpy.mockRestore();
  });

  it("TransactScreen validates LAK precision, reuses Idempotency-Key on retry, and renders Simulated receipt", async () => {
    const queryClient = new QueryClient({
      defaultOptions: { queries: { retry: false, gcTime: 0 }, mutations: { gcTime: 0 } },
    });

    const getSpy = jest.spyOn(apiClient, "GET").mockResolvedValue({
      data: {
        accounts: [
          {
            id: "acc-lak-1",
            account_number: "100000001234",
            currency_code: "LAK",
            status: "ACTIVE",
            ledger_balance: "500000",
            available_balance: "500000",
            created_at: "2026-01-01T00:00:00Z",
          },
        ],
        totals_by_currency: { LAK: "500000" },
      },
      error: undefined,
      response: new Response(null, { status: 200 }),
    } as never);

    const sentKeys: string[] = [];
    const postSpy = jest.spyOn(apiClient, "POST").mockImplementation((async (
      _path: unknown,
      options: unknown,
    ) => {
      const key = (options as { params: { header: { "Idempotency-Key": string } } }).params.header[
        "Idempotency-Key"
      ];
      sentKeys.push(key);
      if (sentKeys.length === 1) {
        return {
          data: undefined,
          error: {
            error: { code: "IDEMPOTENCY_IN_FLIGHT", message: "In flight" },
            request_id: "req-1",
            timestamp: "2026-12-01T00:00:00Z",
          },
          response: new Response(null, { status: 409 }),
        };
      }
      return {
        data: {
          id: "txn-999",
          type: "DEPOSIT",
          status: "COMPLETED",
          amount: "100000",
          currency_code: "LAK",
          category: "SALARY",
          destination_account_id: "acc-lak-1",
          created_at: "2026-12-01T00:00:00Z",
          simulated: true,
        },
        error: undefined,
        response: new Response(null, { status: 201 }),
      };
    }) as never);

    const { getByTestId, findByTestId, findByText } = render(
      <QueryClientProvider client={queryClient}>
        <I18nProvider initialLanguage="en">
          <PrivacyProvider isAuthenticated={true} isAuthLoading={false}>
            <TransactScreen />
          </PrivacyProvider>
        </I18nProvider>
      </QueryClientProvider>,
    );

    await findByTestId("select-account-LAK");

    // LAK rejects decimals
    fireEvent.changeText(getByTestId("transact-amount-input"), "100000.50");
    expect(getByTestId("amount-error-text")).toBeTruthy();

    // Valid LAK integer proceeds to CONFIRM
    fireEvent.changeText(getByTestId("transact-amount-input"), "100000");
    fireEvent.press(getByTestId("review-transact-btn"));

    await findByTestId("locked-idempotency-key");

    // First submit returns 409 IDEMPOTENCY_IN_FLIGHT and reveals Retry (Same Key)
    fireEvent.press(getByTestId("confirm-submit-btn"));
    await findByText("Retry (Same Key)");
    expect(sentKeys).toHaveLength(1);

    // Retry reuses the EXACT same Idempotency-Key and lands on RECEIPT with Simulated banner
    fireEvent.press(getByTestId("confirm-submit-btn"));
    await findByTestId("transaction-receipt");

    expect(sentKeys).toHaveLength(2);
    expect(sentKeys[0]).toBe(sentKeys[1]);
    expect(getByTestId("simulated-banner")).toBeTruthy();

    queryClient.clear();
    getSpy.mockRestore();
    postSpy.mockRestore();
  });

  it("keeps Review disabled when recipient account lookup returns not_found", async () => {
    const queryClient = new QueryClient({
      defaultOptions: { queries: { retry: false, gcTime: 0 }, mutations: { gcTime: 0 } },
    });

    const getSpy = jest.spyOn(apiClient, "GET").mockImplementation((async (path: string) => {
      if (path === "/api/v1/accounts/lookup") {
        return {
          data: undefined,
          error: { error: { code: "ACCOUNT_NOT_FOUND", message: "Not found" } },
          response: new Response(null, { status: 404 }),
        };
      }
      if (path === "/api/v1/accounts") {
        return {
          data: {
            accounts: [
              {
                id: "acc-thb-1",
                account_number: "100000009999",
                currency_code: "THB",
                status: "ACTIVE",
                ledger_balance: "2500.00",
                available_balance: "2500.00",
                created_at: "2026-01-01T00:00:00Z",
              },
            ],
            totals_by_currency: { THB: "2500.00" },
          },
          error: undefined,
          response: new Response(null, { status: 200 }),
        };
      }
      return {
        data: { items: [] },
        error: undefined,
        response: new Response(null, { status: 200 }),
      };
    }) as never);

    const { getByTestId, findByTestId, getByPlaceholderText } = render(
      <QueryClientProvider client={queryClient}>
        <I18nProvider initialLanguage="en">
          <PrivacyProvider isAuthenticated={true} isAuthLoading={false}>
            <TransactScreen />
          </PrivacyProvider>
        </I18nProvider>
      </QueryClientProvider>,
    );

    fireEvent.press(getByTestId("transact-tab-TRANSFER"));
    await findByTestId("select-account-THB");

    fireEvent.changeText(getByPlaceholderText("Enter recipient account number"), "999999999999");
    fireEvent.changeText(getByTestId("transact-amount-input"), "100");

    await waitFor(() => {
      expect(getSpy).toHaveBeenCalledWith(
        "/api/v1/accounts/lookup",
        expect.objectContaining({
          params: { query: { account_number: "999999999999" } },
        }),
      );
    });

    expect(getByTestId("review-transact-btn").props.accessibilityState?.disabled).toBe(true);

    queryClient.clear();
    getSpy.mockRestore();
  });
});
