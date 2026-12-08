"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { Flag, LayoutDashboard, FileSpreadsheet, MessagesSquare, ListChecks, Sparkles, Truck, X } from "@/components/icons";

import { LanguageToggle, useT } from "@/lib/i18n";
import { cn } from "@/lib/utils";
import RailBrand from "@/components/layout/RailBrand";

// Labels are English source strings, translated with t() where they render.
const items = [
  { href: "/portal", label: "Dashboard", icon: LayoutDashboard },
  { href: "/portal/assistant", label: "HI Assistant", icon: Sparkles },
  { href: "/portal/pos", label: "My Purchase Orders", icon: FileSpreadsheet },
  { href: "/portal/tasks", label: "Tasks", icon: ListChecks },
  { href: "/portal/communication", label: "Communication Hub", icon: MessagesSquare },
  { href: "/portal/issues", label: "Raise an Issue", icon: Flag },
  { href: "/portal/asn", label: "ASN Portal", icon: Truck },
];

function isActive(path: string, href: string) {
  if (href === "/portal") return path === "/portal";
  return path === href || path.startsWith(`${href}/`);
}

function NavList({ onNavigate }: { onNavigate?: () => void }) {
  const path = usePathname();
  const { t } = useT();
  return (
    <nav aria-label={t("Supplier navigation")} className="space-y-1">
      {items.map((it) => {
        const active = isActive(path, it.href);
        const Icon = it.icon;
        return (
          <Link
            key={it.href}
            href={it.href}
            onClick={onNavigate}
            aria-current={active ? "page" : undefined}
            className={cn(
              "group relative flex items-center gap-3 rounded-md px-3 py-2 text-sm font-medium active:scale-[0.97]",
              active
                ? "bg-card text-brand-dark shadow-sm ring-1 ring-inset ring-brand-border before:absolute before:inset-y-2 before:left-0 before:w-[3px] before:rounded-r-full before:bg-signal-red"
                : "text-brand-muted hover:bg-card hover:text-brand-dark",
            )}
          >
            <Icon
              size={16}
              strokeWidth={1.8}
              className={cn("shrink-0", active ? "text-signal-red" : "text-brand-muted group-hover:text-brand-muted")}
            />
            <span className="truncate">{t(it.label)}</span>
          </Link>
        );
      })}
    </nav>
  );
}

/** English label of the page at `path`, for the top bar (translate with t()). */
export function currentNavLabel(path: string): string | null {
  const hit = items.filter((it) => isActive(path, it.href)).sort((a, b) => b.href.length - a.href.length)[0];
  return hit ? hit.label : null;
}

export default function SupplierSidebar({ open = false, onClose }: { open?: boolean; onClose?: () => void }) {
  const { t } = useT();
  return (
    <>
      <aside className="nav-shell hidden w-64 shrink-0 md:block">
        <div className="sticky top-0 flex h-screen flex-col">
          <RailBrand title={t("Supplier Portal")} href="/portal" />
          <div className="flex-1 overflow-y-auto px-3 py-5">
            <NavList />
          </div>
        </div>
      </aside>

      {open && (
        <div className="fixed inset-0 z-40 md:hidden">
          <button type="button" className="mobile-nav-backdrop absolute inset-0 bg-black/30" onClick={onClose} aria-label={t("Close navigation")} />
          <aside className="nav-shell mobile-nav-drawer relative h-full w-[min(20rem,86vw)] shadow-2xl">
            <div className="flex h-16 items-center justify-between border-b border-brand-border px-4">
              <div>
                <div className="text-sm font-semibold text-brand-dark">{t("Supplier Portal")}</div>
                <div className="text-[11px] text-brand-muted">{t("Orders and shipments")}</div>
              </div>
              <button type="button" onClick={onClose} className="rounded-md p-2 text-brand-muted hover:bg-subtle" aria-label={t("Close navigation")}>
                <X size={18} />
              </button>
            </div>
            <div className="h-[calc(100vh-4rem)] overflow-y-auto px-3 py-5">
              {/* Phones: the topbar has no room for EN | मराठी, so it sits here. */}
              <div className="mb-4 flex items-center justify-between px-3">
                <span className="text-xs font-medium text-brand-muted">{t("Language")}</span>
                <LanguageToggle />
              </div>
              <NavList onNavigate={onClose} />
            </div>
          </aside>
        </div>
      )}
    </>
  );
}
