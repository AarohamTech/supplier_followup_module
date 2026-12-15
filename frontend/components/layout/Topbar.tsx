"use client";

import { LogOut, Menu } from "@/components/icons";
import Link from "next/link";
import { usePathname } from "next/navigation";

import { Logo, ZanvarMark } from "@/components/brand/Logo";
import { isEmployeeAccount, useAuth } from "@/lib/auth";
import CompanySwitcher from "@/components/layout/CompanySwitcher";
import NotificationBell from "@/components/NotificationBell";
import ThemeToggle from "@/components/layout/ThemeToggle";
import { currentNav } from "@/components/layout/Sidebar";

const ROLE_LABEL: Record<string, string> = {
  admin: "Administrator",
  manager: "Manager",
  user: "User",
  account: "Account",
  viewer: "Viewer",
};

export default function Topbar({ onMenuClick }: { onMenuClick?: () => void }) {
  const { user, company, logout } = useAuth();
  const name = user?.full_name || user?.email || "User";
  const initial = name.charAt(0).toUpperCase();
  const isStaff = !!user && user.supplier_id == null && !isEmployeeAccount(user);
  const brandName = company?.brand_name || "H-Connect";
  const nav = currentNav(usePathname());

  return (
    <header className="app-topbar sticky top-0 z-30">
      <div className="mx-auto flex h-16 max-w-[1600px] items-center gap-2 px-4 sm:gap-4 sm:px-6 lg:px-8">
        <button
          type="button"
          onClick={onMenuClick}
          className="grid h-9 w-9 place-items-center rounded-md text-brand-muted hover:bg-subtle hover:text-brand-dark md:hidden"
          aria-label="Open navigation"
        >
          <Menu size={18} />
        </button>
        {/* Phones: the rail is hidden, so the brand stays here. */}
        <Link href="/" className="flex min-w-0 items-center gap-2 sm:gap-3 md:hidden" aria-label="Home">
          <ZanvarMark size={32} />
          <span className="shrink-0 text-signal-red">
            <Logo size={30} />
          </span>
          <div className="flex min-w-0 flex-col">
            <span className="truncate text-sm font-semibold leading-tight text-brand-dark sm:text-[15px]">
              {brandName}
            </span>
          </div>
        </Link>
        {/* Desktop: the brand is in the rail; show where you are. */}
        {nav && (
          <div className="hidden min-w-0 items-center gap-1.5 text-sm md:flex">
            <span className="text-brand-muted">{nav.group}</span>
            <span aria-hidden className="text-brand-border">/</span>
            <span className="truncate font-medium text-brand-dark">{nav.label}</span>
          </div>
        )}
        <div className="flex-1" />
        {isStaff && <CompanySwitcher />}
        <ThemeToggle />
        <NotificationBell />
        <div className="hidden h-6 w-px bg-brand-border sm:block" />
        <div className="flex items-center gap-1 sm:gap-2.5">
          <div className="hidden text-right sm:block">
            <div className="text-sm font-medium">{name}</div>
            <div className="text-xs text-brand-muted">
              {ROLE_LABEL[user?.role ?? ""] ?? user?.role}
            </div>
          </div>
          <div className="flex h-8 w-8 items-center justify-center rounded-full bg-signal-red/10 text-xs font-semibold text-signal-red ring-1 ring-inset ring-signal-red/20">
            {initial}
          </div>
          <button
            onClick={logout}
            title="Sign out"
            className="grid h-9 w-9 place-items-center rounded-md text-brand-muted hover:bg-subtle hover:text-signal-red"
          >
            <LogOut size={18} />
          </button>
        </div>
      </div>
    </header>
  );
}
