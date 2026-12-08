import Link from "next/link";
import { MessagesSquare, ShieldAlert } from "@/components/icons";

import SyncCard from "@/components/dashboard/SyncCard";
import SupplierMasterCard from "@/components/dashboard/SupplierMasterCard";
import EmailMasterCard from "@/components/dashboard/EmailMasterCard";
import AlertsCard from "@/components/dashboard/AlertsCard";
import KpiStrip from "@/components/dashboard/KpiStrip";
import FiltersBar from "@/components/procurement/FiltersBar";
import QuickFilters from "@/components/procurement/QuickFilters";
import PoTable from "@/components/procurement/PoTable";
import ActionCenter from "@/components/dashboard/ActionCenter";
import RecentReplies from "@/components/dashboard/RecentReplies";
import NoReplySince from "@/components/dashboard/NoReplySince";
import AIInsights from "@/components/dashboard/AIInsights";
import OverdueDonut from "@/components/dashboard/OverdueDonut";
import StatusDonut from "@/components/dashboard/StatusDonut";
import SupplierChart from "@/components/dashboard/SupplierChart";
import EmployeeFilter from "@/components/dashboard/EmployeeFilter";
import MailEngineStatusCard from "@/components/dashboard/MailEngineStatusCard";
import BuyerCockpit from "@/components/dashboard/BuyerCockpit";
import LazyMount from "@/components/LazyMount";

export default function DashboardPage() {
  return (
    <div className="space-y-6">
      <BuyerCockpit />

      <div className="flex flex-wrap items-end justify-between gap-3 border-t border-brand-border pt-8">
        <div>
          <h2 className="font-display text-xl font-semibold text-brand-dark">Control tower</h2>
          <p className="mt-0.5 text-sm text-brand-muted">Every open line, supplier and signal.</p>
        </div>
        <div className="flex flex-wrap gap-2">
          <Link href="/mail-history" className="btn-outline">
            <MessagesSquare size={14} /> Communication hub
          </Link>
          <Link href="/black-followups" className="btn-primary">
            <ShieldAlert size={14} /> Black follow-ups
          </Link>
        </div>
      </div>

      <KpiStrip />

      <div className="grid items-start gap-5 xl:grid-cols-[minmax(0,1fr)_20rem]">
        <div className="min-w-0 space-y-5">
          <div className="grid gap-4 sm:grid-cols-3">
            <SupplierMasterCard />
            <EmailMasterCard />
            <AlertsCard />
          </div>

          <section id="po-workspace" className="card overflow-hidden scroll-mt-20">
            <div className="px-5 pt-5">
              <h2 className="font-display text-[17px] font-semibold text-brand-dark">Purchase order workspace</h2>
              <p className="mt-0.5 text-[13px] text-brand-muted">Narrow the live queue by employee, supplier, signal or order reference.</p>
            </div>
            <div className="space-y-3 p-5 pt-4">
              <div className="max-w-xs">
                <EmployeeFilter />
              </div>
              <FiltersBar />
            </div>
            <div className="border-t border-brand-border px-4 py-3">
              <QuickFilters />
            </div>
          </section>

          <PoTable />
        </div>

        <aside className="space-y-4 xl:sticky xl:top-20">
          <SyncCard />
          <NoReplySince />
          <ActionCenter />
          <RecentReplies />
        </aside>
      </div>

      <LazyMount minHeight={340}>
        <section>
          <div className="mb-4">
            <h2 className="font-display text-xl font-semibold text-brand-dark">Operational intelligence</h2>
            <p className="mt-0.5 text-sm text-brand-muted">Risk signals and workload patterns derived from the current queue.</p>
          </div>
          <div className="grid grid-cols-1 gap-4 md:grid-cols-2 xl:grid-cols-4">
            <AIInsights />
            <OverdueDonut />
            <StatusDonut drillable />
            <SupplierChart drillable />
          </div>
        </section>
      </LazyMount>

      <LazyMount minHeight={120}>
        <MailEngineStatusCard />
      </LazyMount>
    </div>
  );
}
