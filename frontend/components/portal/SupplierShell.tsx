"use client";

import { usePathname } from "next/navigation";
import { LogOut, Menu } from "@/components/icons";

import { Logo, ZanvarMark } from "@/components/brand/Logo";
import { useAuth } from "@/lib/auth";
import SupplierSidebar, { currentNavLabel } from "@/components/portal/SupplierSidebar";
import NotificationBell from "@/components/NotificationBell";
import ThemeToggle from "@/components/layout/ThemeToggle";
import { LanguageToggle, useT } from "@/lib/i18n";

/**
 * Chrome for supplier portal accounts: a branded topbar + the supplier sidebar.
 * Deliberately omits the staff `StoreBootstrap` (which calls staff-only APIs).
 */
export default function SupplierShell({
  children,
  open,
  onMenuClick,
  onClose,
}: {
  children: React.ReactNode;
  open: boolean;
  onMenuClick: () => void;
  onClose: () => void;
}) {
  const { user, logout } = useAuth();
  const pathname = usePathname();
  const pageLabel = currentNavLabel(pathname);
  const { t } = useT();
  const name = user?.supplier_name || user?.full_name || user?.email || t("Supplier");
  const initial = name.charAt(0).toUpperCase();

  return (
    <div className="flex min-h-screen bg-brand-surface">
      <SupplierSidebar open={open} onClose={onClose} />
      <div className="flex min-w-0 flex-1 flex-col">
      <header className="app-topbar sticky top-0 z-30">
        <div className="mx-auto flex h-16 max-w-[1600px] items-center gap-2 px-4 sm:gap-4 sm:px-6 lg:px-8">
          <button
            type="button"
            onClick={onMenuClick}
            className="grid h-9 w-9 place-items-center rounded-md text-brand-muted hover:bg-subtle hover:text-brand-dark md:hidden"
            aria-label={t("Open navigation")}
          >
            <Menu size={18} />
          </button>
          {/* Phones: the rail is hidden, so the brand stays here. */}
          <div className="flex min-w-0 items-center gap-2 sm:gap-3 md:hidden">
            <ZanvarMark size={32} />
            <span className="shrink-0 text-signal-red">
              <Logo size={30} />
            </span>
            <div className="flex min-w-0 flex-col">
              <span className="truncate text-sm font-semibold leading-tight text-brand-dark sm:text-[15px]">
                {t("Supplier Portal")}
              </span>
            </div>
          </div>
          {/* Desktop: the brand is in the rail; show where you are. */}
          {pageLabel && (
            <div className="hidden min-w-0 items-center gap-1.5 text-sm md:flex">
              <span className="text-brand-muted">{t("Supplier Portal")}</span>
              <span aria-hidden className="text-brand-border">/</span>
              <span className="truncate font-medium text-brand-dark">{t(pageLabel)}</span>
            </div>
          )}
          <div className="flex-1" />
          <div className="flex items-center gap-1 sm:gap-2.5">
            {/* EN | मराठी — on phones it lives in the menu drawer (SupplierSidebar). */}
            <LanguageToggle className="hidden sm:inline-flex" />
            <ThemeToggle />
            <NotificationBell />
            <div className="hidden h-6 w-px bg-brand-border sm:block" />
            <div className="hidden text-right sm:block">
              <div className="text-sm font-medium">{name}</div>
              <div className="text-xs text-brand-muted">{t("Supplier")}</div>
            </div>
            <div className="flex h-8 w-8 items-center justify-center rounded-full bg-signal-red/10 text-xs font-semibold text-signal-red ring-1 ring-inset ring-signal-red/20">
              {initial}
            </div>
            <button
              onClick={logout}
              title={t("Sign out")}
              aria-label={t("Sign out")}
              className="grid h-9 w-9 place-items-center rounded-md text-brand-muted hover:bg-subtle hover:text-signal-red"
            >
              <LogOut size={18} />
            </button>
          </div>
        </div>
      </header>

      <main
          key={pathname}
          className="mx-auto w-full max-w-[1600px] min-w-0 flex-1 px-4 py-6 sm:px-6 lg:px-8"
        >
          {children}
        </main>
      </div>
    </div>
  );
}
