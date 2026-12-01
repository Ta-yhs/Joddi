/** @type {import('tailwindcss').Config} */
module.exports = {
  content: ["./app/**/*.{ts,tsx}", "./src/**/*.{ts,tsx}"],
  presets: [require("nativewind/preset")],
  darkMode: "class",
  theme: {
    extend: {
      colors: {
        canvas: "var(--color-canvas)",
        surface: "var(--color-surface)",
        elevated: "var(--color-elevated)",
        line: "var(--color-line)",
        fg: "var(--color-fg)",
        muted: "var(--color-muted)",
        accent: "var(--color-accent)",
        "accent-fg": "var(--color-accent-fg)",
        link: "var(--color-link)",
        ai: "var(--color-ai)",
        "ai-fg": "var(--color-ai-fg)",
        thb: "#38bdf8",
        usd: "#10b981",
        lak: "#f59e0b",
        credit: "#10b981",
        debit: "#f43f5e",
        sim: "#f59e0b",
      },
    },
  },
  plugins: [],
};
