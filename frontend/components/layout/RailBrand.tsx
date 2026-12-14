"use client";

import Link from "next/link";

import { Logo, ZanvarMark } from "@/components/brand/Logo";
import { MenuLines } from "@/components/icons";

/**
 * Brand block at the top of the dark navigation rail. The rail runs the full
 * height of the window, so the logo lives here and the top bar only spans the
 * page column. Same height as the top bar (h-16) so their bottom edges line up.
 *
 * With `onToggle`, a ☰ button at the right end shrinks the rail to icons only
 * (`collapsed`); collapsed, the block is just that button, to open it again.
 */
export default function RailBrand({
  title,
  href,
  collapsed = false,
  onToggle,
}: {
  title: string;
  href: string;
  collapsed?: boolean;
  onToggle?: () => void;
}) {
  const toggle = onToggle ? (
    <button
      type="button"
      onClick={onToggle}
      aria-label={collapsed ? "Expand navigation" : "Collapse navigation"}
      aria-expanded={!collapsed}
      title={collapsed ? "Expand menu" : "Collapse menu"}
      className="grid h-9 w-9 shrink-0 place-items-center rounded-md text-brand-muted hover:bg-card hover:text-brand-dark active:scale-[0.97]"
    >
      <MenuLines size={20} />
    </button>
  ) : null;

  if (collapsed && toggle) {
    return (
      <div className="flex h-16 shrink-0 items-center justify-center border-b border-white/[0.06]">{toggle}</div>
    );
  }

  return (
    <div className="flex h-16 shrink-0 items-center gap-1 border-b border-white/[0.06] pl-4 pr-2">
      <Link href={href} aria-label={`${title}, home`} className="flex min-w-0 flex-1 items-center gap-2.5">
        <ZanvarMark size={30} />
        <span className="shrink-0 text-signal-red">
          <Logo size={28} />
        </span>
        <span className="truncate text-[15px] font-semibold leading-tight text-brand-dark">{title}</span>
      </Link>
      {toggle}
    </div>
  );
}
