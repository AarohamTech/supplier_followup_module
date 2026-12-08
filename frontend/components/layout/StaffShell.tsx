"use client";

import { useState } from "react";
import { usePathname } from "next/navigation";

import Sidebar from "@/components/layout/Sidebar";
import Topbar from "@/components/layout/Topbar";
import StoreBootstrap from "@/components/StoreBootstrap";
import MailDraftModal from "@/components/MailDraftModal";
import SendToaster from "@/components/SendToaster";

/**
 * The internal staff app's chrome: data bootstrap, dark rail, top bar, the
 * global mail draft modal and send toaster. Split out of AppShell so it loads
 * as its own chunk, and supplier or employee accounts never download it.
 */
export default function StaffShell({ children }: { children: React.ReactNode }) {
  const pathname = usePathname();
  const [sidebarOpen, setSidebarOpen] = useState(false);
  const [lastPath, setLastPath] = useState(pathname);
  if (lastPath !== pathname) {
    setLastPath(pathname);
    setSidebarOpen(false);
  }
  return (
    <>
      <StoreBootstrap />
      <div className="flex min-h-screen bg-brand-surface">
        <Sidebar open={sidebarOpen} onClose={() => setSidebarOpen(false)} />
        <div className="flex min-w-0 flex-1 flex-col">
          <Topbar onMenuClick={() => setSidebarOpen(true)} />
          <main
            key={pathname}
            className="mx-auto w-full max-w-[1600px] min-w-0 flex-1 px-4 py-6 sm:px-6 lg:px-8"
          >
            {children}
          </main>
        </div>
      </div>
      <MailDraftModal />
      <SendToaster />
    </>
  );
}
