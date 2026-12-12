export const en = {
  common: {
    appName: "Joddi Lite",
    simulatedBanner: "Simulated - no real money",
    loading: "Loading...",
    retry: "Retry",
    cancel: "Cancel",
    confirm: "Confirm",
    back: "Back",
    save: "Save",
  },
  nav: {
    accounts: "Accounts",
    transact: "Transact",
    history: "History",
    aiAssistant: "AI Assistant",
    profile: "Profile",
    admin: "Mini Admin",
  },
  auth: {
    login: "Sign In",
    register: "Create Account",
    logout: "Sign Out",
    adminWebOnlyTitle: "Web Admin Console Required",
    adminWebOnlyBody:
      "Administrator tools (reversals, reconciliations, and audit logs) are available exclusively on the Joddi Web Console.",
  },
  accountStatus: {
    ACTIVE: "Active",
    FROZEN: "Frozen",
    CLOSED: "Closed",
  },
  transactionType: {
    DEPOSIT: "Simulated Deposit",
    WITHDRAWAL: "Simulated Withdrawal",
    TRANSFER: "Transfer",
    REVERSAL: "Reversal",
    FEE: "Fee",
    INTEREST: "Interest",
  },
  transactionStatus: {
    PENDING: "Pending",
    PROCESSING: "Processing",
    COMPLETED: "Completed",
    FAILED: "Failed",
    REVERSED: "Reversed",
  },
  category: {
    FOOD: "Food",
    TRANSPORT: "Transport",
    SHOPPING: "Shopping",
    BILLS: "Bills",
    SALARY: "Salary",
    TRANSFER: "Transfer",
    OTHER: "Other",
  },
  ai: {
    title: "AI Finance Assistant",
    readOnlyBadge: "Read-Only Assistant",
    toolsUsed: "Tools used",
    dataPeriod: "Data period",
    fallbackNotice: "Displayed directly from verified backend calculations.",
  },
} as const;

export type TranslationDictionary = {
  [K in keyof typeof en]: {
    [P in keyof (typeof en)[K]]: string;
  };
};
