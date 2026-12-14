"use client";

import Link from "next/link";

import { Logo, ZanvarMark } from "@/components/brand/Logo";

/**
 * Brand block at the top of the dark navigation rail. The rail runs the full
 * height of the window, so the logo lives here and the top bar only spans the
 * page column. Same height as the top bar (h-16) so their bottom edges line up.
 * `compact` (the rail shrunk to icons) shows only the round Zanvar mark.
 */
export default function RailBrand({ title, href, compact = false }: { title: string; href: string; compact?: boolean }) {
  return (
    <Link
      href={href}
      aria-label={`${title}, home`}
      className={`flex h-16 shrink-0 items-center gap-2.5 border-b border-white/[0.06] ${compact ? "justify-center px-0" : "px-4"}`}
    >
      <ZanvarMark size={30} />
      {!compact && (
        <>
          <span className="shrink-0 text-signal-red">
            <Logo size={28} />
          </span>
          <span className="truncate text-[15px] font-semibold leading-tight text-brand-dark">{title}</span>
        </>
      )}
    </Link>
  );
}
