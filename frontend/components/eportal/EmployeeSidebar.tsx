"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { ClipboardList, FileText, LayoutDashboard, FileSpreadsheet, Inbox, Mail, MessagesSquare, ListChecks, ListFilter, PieChart, Send, Truck, UserCheck, X, CalendarCheck, PackageCheck, Phone
} from "@/components/icons";

import { cn } from "@/lib/utils";
import RailBrand from "@/components/layout/RailBrand";
import { useAuth } from "@/lib/auth";
import { useT } from "@/lib/i18n";
import type { AuthUser } from "@/lib/types";

// Admin-style screens an employee sees only while holding the matching
// permission flag (granted by default; an admin can switch it off per employee).
const permissionItems: {
  href: string;
  label: string;
  icon: typeof Mail;
  allowed: (u: AuthUser | null) => boolean;
}[] = [
  {
    href: "/eportal/supplier-assignments",
    label: "Supplier Assignment",
    icon: UserCheck,
    allowed: (u) => !!u && u.can_manage_supplier_assignments !== false,
  },
  {
    href: "/eportal/email-master",
    label: "Email Master",
    icon: Mail,
    allowed: (u) => !!u && u.can_manage_email_master !== false,
  },
];

const items = [
  { href: "/eportal", label: "Dashboard", icon: LayoutDashboard },
  { href: "/eportal/pos", label: "My Purchase Orders", icon: FileSpreadsheet },
  { href: "/eportal/orders", label: "My Orders", icon: ClipboardList },
  { href: "/eportal/followups", label: "Black Follow-ups", icon: ListFilter },
  { href: "/eportal/po-approvals", label: "PO Approvals", icon: PackageCheck },
  { href: "/eportal/commitment-approvals", label: "Commitment Approvals", icon: CalendarCheck },
  { href: "/eportal/tasks", label: "My Tasks", icon: ListChecks },
  { href: "/eportal/calls", label: "My Calls", icon: Phone },
  { href: "/eportal/communication", label: "Communication", icon: MessagesSquare },
  { href: "/eportal/compose", label: "Compose Mail", icon: Send },
  { href: "/eportal/shipments", label: "My Shipments", icon: Truck },
  { href: "/eportal/mails", label: "My Customer Mails", icon: Inbox },
  { href: "/eportal/workload", label: "My Workload", icon: PieChart },
  { href: "/eportal/payment-requests", label: "Advance Payment Sheet", icon: FileText },
];

function isActive(path: string, href: string) {
  if (href === "/eportal") return path === "/eportal";
  return path === href || path.startsWith(`${href}/`);
}

function NavList({ onNavigate }: { onNavigate?: () => void }) {
  const { t } = useT();
  const { user } = useAuth();
  const path = usePathname();
  const visible = [...items, ...permissionItems.filter((it) => it.allowed(user))];
  return (
    <nav aria-label="Employee navigation" className="space-y-1">
      {visible.map((it) => {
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
  const hit = [...items, ...permissionItems].filter((it) => isActive(path, it.href)).sort((a, b) => b.href.length - a.href.length)[0];
  return hit ? hit.label : null;
}

export default function EmployeeSidebar({ open = false, onClose }: { open?: boolean; onClose?: () => void }) {
  const { t } = useT();
  return (
    <>
      <aside className="nav-shell hidden w-64 shrink-0 md:block">
        <div className="sticky top-0 flex h-screen flex-col">
          <RailBrand title={t("Employee Portal")} href="/eportal" />
          <div className="flex-1 overflow-y-auto px-3 py-5">
            <NavList />
          </div>
        </div>
      </aside>

      {open && (
        <div className="fixed inset-0 z-40 md:hidden">
          <button type="button" className="mobile-nav-backdrop absolute inset-0 bg-black/30" onClick={onClose} aria-label="Close navigation" />
          <aside className="nav-shell mobile-nav-drawer relative h-full w-[min(20rem,86vw)] shadow-2xl">
            <div className="flex h-16 items-center justify-between border-b border-brand-border px-4">
              <div>
                <div className="text-sm font-semibold text-brand-dark">{t("Employee Portal")}</div>
                <div className="text-[11px] text-brand-muted">{t("Your purchase orders")}</div>
              </div>
              <button type="button" onClick={onClose} className="rounded-md p-2 text-brand-muted hover:bg-subtle" aria-label="Close navigation">
                <X size={18} />
              </button>
            </div>
            <div className="h-[calc(100vh-4rem)] overflow-y-auto px-3 py-5">
              <NavList onNavigate={onClose} />
            </div>
          </aside>
        </div>
      )}
    </>
  );
}
