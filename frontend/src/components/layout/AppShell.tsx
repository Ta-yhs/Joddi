import type { ReactNode } from "react";
import { NavLink, useLocation } from "react-router-dom";
import {
  ArrowLeftRight,
  Clock,
  Eye,
  EyeOff,
  Home,
  MailWarning,
  Moon,
  ShieldCheck,
  Sparkles,
  Sun,
  User,
  Wallet,
} from "lucide-react";
import { useAuth } from "@/contexts/AuthContext";
import { useI18n } from "@/contexts/I18nContext";
import { usePrivacy } from "@/contexts/PrivacyContext";
import { useTheme } from "@/contexts/ThemeContext";
import { cn } from "@/lib/utils";

interface NavItem {
  to: string;
  label: string;
  icon: ReactNode;
  accentAi?: boolean;
  end?: boolean;
}

export function AppShell({ children }: { children: ReactNode }) {
  const { user } = useAuth();
  const { language, toggleLanguage, ui } = useI18n();
  const { theme, toggleTheme } = useTheme();
  const { hidden, toggleHidden } = usePrivacy();
  const location = useLocation();

  const isAdmin = user?.role === "ADMIN";

  const customerNav: NavItem[] = [
    { to: "/", label: ui.nav.dashboard, icon: <Home className="h-4 w-4" />, end: true },
    { to: "/accounts", label: ui.nav.accounts, icon: <Wallet className="h-4 w-4" /> },
    { to: "/transfer", label: ui.nav.transact, icon: <ArrowLeftRight className="h-4 w-4" /> },
    { to: "/transactions", label: ui.nav.history, icon: <Clock className="h-4 w-4" /> },
    {
      to: "/assistant",
      label: ui.nav.aiCopilot,
      icon: <Sparkles className="h-4 w-4" />,
      accentAi: true,
    },
  ];

  const pageTitle = (() => {
    const p = location.pathname;
    if (p === "/") return ui.nav.dashboard;
    if (p.startsWith("/accounts")) return ui.nav.accounts;
    if (p.startsWith("/transfer")) return ui.nav.transact;
    if (p.startsWith("/transactions")) return ui.nav.history;
    if (p.startsWith("/assistant")) return ui.nav.aiCopilot;
    if (p.startsWith("/admin")) return ui.nav.admin;
    if (p.startsWith("/profile")) return ui.nav.profile;
    return "Joddi Lite";
  })();

  return (
    <div className="flex min-h-[calc(100dvh-2rem)] w-full overflow-x-clip bg-canvas text-fg">
      {/* Desktop Left Sidebar (FlowFin Shell >= 1024px) */}
      <aside className="hidden w-60 shrink-0 flex-col border-r border-line bg-surface lg:flex">
        <div className="flex items-center gap-3 px-5 py-5">
          <div className="flex h-9 w-9 items-center justify-center rounded-xl bg-accent text-base font-extrabold text-accent-fg shadow-sm">
            J
          </div>
          <div className="min-w-0">
            <div className="text-sm font-bold tracking-tight text-fg">Joddi Lite</div>
            <div className="truncate text-[11px] text-muted">{ui.brand.demoBadge}</div>
          </div>
        </div>

        <nav className="flex-1 space-y-1 px-3 py-2" aria-label="Main navigation">
          {!isAdmin &&
            customerNav.map((item) => (
              <NavLink
                key={item.to}
                to={item.to}
                end={item.end}
                className={({ isActive }) =>
                  cn(
                    "flex items-center gap-3 rounded-xl px-3 py-2.5 text-sm font-medium transition-colors",
                    item.accentAi
                      ? isActive
                        ? "bg-ai text-ai-fg font-semibold shadow-sm"
                        : "text-fg hover:bg-ai/15"
                      : isActive
                        ? "bg-accent/12 text-link font-semibold dark:bg-accent/15 dark:text-sky-400"
                        : "text-muted hover:bg-elevated hover:text-fg",
                  )
                }
              >
                {item.icon}
                <span>{item.label}</span>
              </NavLink>
            ))}

          {isAdmin && (
            <>
              <NavLink
                to="/admin"
                className={({ isActive }) =>
                  cn(
                    "flex items-center gap-3 rounded-xl px-3 py-2.5 text-sm font-medium transition-colors",
                    isActive
                      ? "bg-accent/12 text-link font-semibold dark:bg-accent/15 dark:text-sky-400"
                      : "text-muted hover:bg-elevated hover:text-fg",
                  )
                }
              >
                <ShieldCheck className="h-4 w-4" />
                <span>{ui.nav.admin}</span>
              </NavLink>
              <NavLink
                to="/"
                end
                className={({ isActive }) =>
                  cn(
                    "flex items-center gap-3 rounded-xl px-3 py-2.5 text-sm font-medium transition-colors",
                    isActive
                      ? "bg-accent/12 text-link font-semibold dark:bg-accent/15 dark:text-sky-400"
                      : "text-muted hover:bg-elevated hover:text-fg",
                  )
                }
              >
                <Home className="h-4 w-4" />
                <span>{ui.nav.dashboard}</span>
              </NavLink>
            </>
          )}
        </nav>

        <div className="border-t border-line p-3">
          <NavLink
            to="/profile"
            className={({ isActive }) =>
              cn(
                "flex items-center gap-3 rounded-xl px-3 py-2.5 text-sm transition-colors",
                isActive ? "bg-elevated text-fg font-semibold" : "text-muted hover:bg-elevated hover:text-fg",
              )
            }
          >
            <div className="flex h-8 w-8 shrink-0 items-center justify-center rounded-full bg-elevated text-xs font-bold text-fg">
              {(user?.display_name?.[0] ?? "U").toUpperCase()}
            </div>
            <div className="min-w-0 flex-1">
              <div className="truncate text-xs font-semibold text-fg">{user?.display_name}</div>
              <div className="truncate text-[11px] text-muted">{user?.role}</div>
            </div>
          </NavLink>
        </div>
      </aside>

      {/* Main Content Area */}
      <div className="flex min-w-0 flex-1 flex-col">
        {/* Top Header Bar */}
        <header className="sticky top-[31px] z-30 flex h-14 items-center justify-between gap-2 border-b border-line bg-surface/90 px-4 backdrop-blur-md lg:px-6">
          <div className="flex min-w-0 items-center gap-2.5">
            <div className="flex h-7 w-7 shrink-0 items-center justify-center rounded-lg bg-accent text-xs font-extrabold text-accent-fg lg:hidden">
              J
            </div>
            <h1 className="truncate text-base font-bold tracking-tight text-fg">{pageTitle}</h1>
          </div>

          <div className="flex shrink-0 items-center gap-1.5">
            {!isAdmin && (
              <button
                type="button"
                onClick={toggleHidden}
                aria-label={hidden ? ui.controls.showBalances : ui.controls.hideBalances}
                title={hidden ? ui.controls.showBalances : ui.controls.hideBalances}
                data-testid="toggle-privacy-btn"
                className="flex h-8 w-8 cursor-pointer items-center justify-center rounded-lg border border-line bg-elevated text-muted transition-colors hover:text-fg"
              >
                {hidden ? <EyeOff className="h-4 w-4" /> : <Eye className="h-4 w-4" />}
              </button>
            )}

            <button
              type="button"
              onClick={toggleLanguage}
              aria-label={ui.controls.switchLanguage}
              data-testid="toggle-lang-btn"
              className="flex h-8 cursor-pointer items-center justify-center rounded-lg border border-line bg-elevated px-2.5 text-xs font-semibold text-fg transition-colors hover:bg-line/50"
            >
              {language === "en" ? "EN" : "TH"}
            </button>

            <button
              type="button"
              onClick={toggleTheme}
              aria-label={theme === "dark" ? ui.controls.switchToLight : ui.controls.switchToDark}
              title={theme === "dark" ? ui.controls.switchToLight : ui.controls.switchToDark}
              data-testid="toggle-theme-btn"
              className="flex h-8 w-8 cursor-pointer items-center justify-center rounded-lg border border-line bg-elevated text-muted transition-colors hover:text-fg"
            >
              {theme === "dark" ? <Sun className="h-4 w-4" /> : <Moon className="h-4 w-4" />}
            </button>

            <NavLink
              to="/profile"
              aria-label={ui.nav.profile}
              className="flex h-8 w-8 items-center justify-center rounded-lg border border-line bg-elevated text-muted transition-colors hover:text-fg lg:hidden"
            >
              <User className="h-4 w-4" />
            </NavLink>
          </div>
        </header>

        {/* Page Body */}
        <main className="mx-auto w-full max-w-6xl flex-1 px-4 pt-5 pb-24 lg:px-6 lg:pb-10">
          {user && !user.email_verified && (
            <div className="mb-4 flex flex-wrap items-center justify-between gap-2 rounded-xl border border-amber-500/35 bg-amber-500/10 px-4 py-2.5 text-xs text-amber-800 dark:text-amber-300">
              <div className="flex items-center gap-2">
                <MailWarning className="h-4 w-4 shrink-0" />
                <span>{ui.auth.emailUnverifiedBanner}</span>
              </div>
              <NavLink to="/verify-email" className="font-semibold underline">
                {ui.auth.verifyNowLink}
              </NavLink>
            </div>
          )}
          {children}
        </main>
      </div>

      {/* Mobile Bottom Nav Bar (Orbix Shell < 1024px, safe for 360px viewport) */}
      <nav
        aria-label="Mobile navigation"
        className="fixed inset-x-0 bottom-0 z-40 border-t border-line bg-surface/95 px-2 pt-1.5 pb-1.5 backdrop-blur-md pb-safe lg:hidden"
      >
        {isAdmin ? (
          <div className="mx-auto grid max-w-md grid-cols-3 gap-1">
            <NavLink
              to="/admin"
              className={({ isActive }) =>
                cn(
                  "flex flex-col items-center justify-center gap-0.5 rounded-xl py-1.5 text-[11px] font-medium",
                  isActive ? "text-link" : "text-muted",
                )
              }
            >
              <ShieldCheck className="h-5 w-5" />
              <span>{ui.nav.admin}</span>
            </NavLink>
            <NavLink
              to="/"
              end
              className={({ isActive }) =>
                cn(
                  "flex flex-col items-center justify-center gap-0.5 rounded-xl py-1.5 text-[11px] font-medium",
                  isActive ? "text-link" : "text-muted",
                )
              }
            >
              <Home className="h-5 w-5" />
              <span>{ui.nav.homeShort}</span>
            </NavLink>
            <NavLink
              to="/profile"
              className={({ isActive }) =>
                cn(
                  "flex flex-col items-center justify-center gap-0.5 rounded-xl py-1.5 text-[11px] font-medium",
                  isActive ? "text-link" : "text-muted",
                )
              }
            >
              <User className="h-5 w-5" />
              <span>{ui.nav.profile}</span>
            </NavLink>
          </div>
        ) : (
          <div className="mx-auto grid max-w-md grid-cols-5 items-center gap-1">
            <NavLink
              to="/"
              end
              className={({ isActive }) =>
                cn(
                  "flex flex-col items-center justify-center gap-0.5 rounded-xl py-1 text-[11px] font-medium",
                  isActive ? "text-link" : "text-muted",
                )
              }
            >
              <Home className="h-4 w-4" />
              <span className="truncate">{ui.nav.homeShort}</span>
            </NavLink>
            <NavLink
              to="/accounts"
              className={({ isActive }) =>
                cn(
                  "flex flex-col items-center justify-center gap-0.5 rounded-xl py-1 text-[11px] font-medium",
                  isActive ? "text-link" : "text-muted",
                )
              }
            >
              <Wallet className="h-4 w-4" />
              <span className="truncate">{ui.nav.accountsShort}</span>
            </NavLink>
            <NavLink
              to="/assistant"
              className="flex flex-col items-center justify-center"
              aria-label={ui.nav.aiCopilot}
            >
              <span className="flex h-10 w-10 items-center justify-center rounded-2xl bg-ai text-ai-fg shadow-md">
                <Sparkles className="h-5 w-5" />
              </span>
            </NavLink>
            <NavLink
              to="/transfer"
              className={({ isActive }) =>
                cn(
                  "flex flex-col items-center justify-center gap-0.5 rounded-xl py-1 text-[11px] font-medium",
                  isActive ? "text-link" : "text-muted",
                )
              }
            >
              <ArrowLeftRight className="h-4 w-4" />
              <span className="truncate">{ui.nav.transactShort}</span>
            </NavLink>
            <NavLink
              to="/transactions"
              className={({ isActive }) =>
                cn(
                  "flex flex-col items-center justify-center gap-0.5 rounded-xl py-1 text-[11px] font-medium",
                  isActive ? "text-link" : "text-muted",
                )
              }
            >
              <Clock className="h-4 w-4" />
              <span className="truncate">{ui.nav.historyShort}</span>
            </NavLink>
          </div>
        )}
      </nav>
    </div>
  );
}
