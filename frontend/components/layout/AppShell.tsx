"use client";

import { useEffect, useState } from "react";
import { usePathname, useRouter } from "next/navigation";

import dynamic from "next/dynamic";

import { isEmployeeAccount, useAuth } from "@/lib/auth";
import { LogoLoader } from "@/components/brand/Logo";

// Each surface's chrome is its own chunk, so a supplier never downloads the
// staff app (and vice versa). The loaders are named so the right one can be
// started from the URL while the session check is still running.
const loadStaff = () => import("@/components/layout/StaffShell");
const loadSupplier = () => import("@/components/portal/SupplierShell");
const loadEmployee = () => import("@/components/eportal/EmployeeShell");
const shellLoading = () => <FullScreen>Loading...</FullScreen>;
const StaffShell = dynamic(loadStaff, { loading: shellLoading });
const SupplierShell = dynamic(loadSupplier, { loading: shellLoading });
const EmployeeShell = dynamic(loadEmployee, { loading: shellLoading });
const PortalChangePassword = dynamic(() => import("@/components/portal/PortalChangePassword"), { loading: shellLoading });

const PUBLIC_PATHS = ["/login"];
// Pages anyone may open, signed in or not, without the app chrome or any
// redirect (e.g. the PO acknowledgement link a supplier clicks in a mail).
const OPEN_PREFIXES = ["/po-ack/"];

// Session / redirect states. Uses the brand loader instead of bare text so the
// first paint looks like the product, not a blank page.
function FullScreen({ children }: { children: string }) {
  return (
    <div className="flex min-h-screen items-center justify-center" aria-busy="true" aria-live="polite">
      <LogoLoader size={56} label={children} />
    </div>
  );
}

/**
 * Client-side gate around the whole app:
 *  - /login renders bare (no shell)
 *  - supplier accounts get the portal shell (scoped to /portal/*)
 *  - staff accounts get the internal shell (everything else)
 */
export default function AppShell({ children }: { children: React.ReactNode }) {
  const { user, loading } = useAuth();
  const pathname = usePathname();
  const router = useRouter();
  const [sidebarOpen, setSidebarOpen] = useState(false);
  const isPublic = PUBLIC_PATHS.includes(pathname);
  const isOpen = OPEN_PREFIXES.some((p) => pathname.startsWith(p));
  const isSupplier = !!user && user.supplier_id != null;
  const isEmployee = isEmployeeAccount(user);
  const inPortal = pathname === "/portal" || pathname.startsWith("/portal/");
  const inEportal = pathname === "/eportal" || pathname.startsWith("/eportal/");
  const home = isSupplier ? "/portal" : isEmployee ? "/eportal" : "/";

  // Redirect rules run after render to keep hooks order stable.
  useEffect(() => {
    if (loading || isOpen) return;
    if (!user) {
      if (!isPublic) router.replace("/login");
      return;
    }
    if (isPublic) {
      router.replace(home);
      return;
    }
    // Keep each account type inside its own surface.
    if (isSupplier && !inPortal) router.replace("/portal");
    else if (isEmployee && !inEportal) router.replace("/eportal");
    else if (!isSupplier && !isEmployee && (inPortal || inEportal)) router.replace("/");
  }, [loading, user, isPublic, isOpen, isSupplier, isEmployee, inPortal, inEportal, home, router]);

  useEffect(() => {
    setSidebarOpen(false);
  }, [pathname]);

  // Warm the shell this URL will need, in parallel with the session check.
  useEffect(() => {
    if (isOpen || isPublic) return;
    void (inPortal ? loadSupplier() : inEportal ? loadEmployee() : loadStaff());
    // Only the first URL matters; later navigation reuses the loaded chunk.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  // Open pages render bare and never wait on (or react to) the session.
  if (isOpen) return <>{children}</>;

  if (loading) return <FullScreen>Loading...</FullScreen>;

  // Login and any future public pages render without the app chrome.
  if (isPublic) {
    if (user) return <FullScreen>Redirecting...</FullScreen>;
    return <>{children}</>;
  }

  // Not authenticated on a protected route - show a light state while redirecting.
  if (!user) return <FullScreen>Redirecting to sign in...</FullScreen>;

  // ── Supplier portal ─────────────────────────────────────────────────────────
  if (isSupplier) {
    // Force the first-login / post-reset password change before anything else.
    if (user.must_change_password) return <PortalChangePassword />;
    if (!inPortal) return <FullScreen>Opening your portal...</FullScreen>;
    return (
      <SupplierShell open={sidebarOpen} onMenuClick={() => setSidebarOpen(true)} onClose={() => setSidebarOpen(false)}>
        {children}
      </SupplierShell>
    );
  }

  // ── Employee portal ───────────────────────────────────────────────────────────
  if (isEmployee) {
    if (user.must_change_password) return <PortalChangePassword />;
    if (!inEportal) return <FullScreen>Opening your portal...</FullScreen>;
    return (
      <EmployeeShell open={sidebarOpen} onMenuClick={() => setSidebarOpen(true)} onClose={() => setSidebarOpen(false)}>
        {children}
      </EmployeeShell>
    );
  }

  // ── Internal staff app ───────────────────────────────────────────────────────
  if (inPortal || inEportal) return <FullScreen>Redirecting...</FullScreen>;

  return <StaffShell>{children}</StaffShell>;
}
