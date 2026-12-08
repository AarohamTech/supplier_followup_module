"use client";
import { ChevronRight, Clock, Edit3, Mail, BarChart3 } from "@/components/icons";
import Link from "next/link";
import { Panel } from "./viz";

const actions = [
  { icon: Mail, title: "Generate follow-up", desc: "Open the PO mail queue", href: "/po-followups" },
  { icon: Clock, title: "Communication history", desc: "Review drafts and sent mail", href: "/mail-history" },
  { icon: Edit3, title: "Supplier email mapping", desc: "Maintain delivery addresses", href: "/emails" },
  { icon: BarChart3, title: "Procurement reports", desc: "Review delay patterns", href: "/reports" },
];

export default function ActionCenter() {
  return (
    <Panel title="Quick actions">
      <div className="-mx-2 -mb-1 flex flex-col">
        {actions.map((a) => {
          const I = a.icon;
          return (
            <Link key={a.title} href={a.href} className="group flex items-center gap-3 rounded-lg px-2 py-2 transition-colors hover:bg-subtle active:scale-[0.99]">
              <I size={16} className="shrink-0 text-brand-muted transition-colors group-hover:text-brand-dark" />
              <span className="min-w-0 flex-1">
                <span className="block truncate text-sm font-medium text-brand-dark">{a.title}</span>
                <span className="block truncate text-xs text-brand-muted">{a.desc}</span>
              </span>
              <ChevronRight size={15} className="text-brand-muted/60 transition-transform group-hover:translate-x-0.5 group-hover:text-brand-muted" />
            </Link>
          );
        })}
      </div>
    </Panel>
  );
}
