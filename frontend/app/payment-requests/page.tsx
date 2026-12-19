"use client";

import RequesterPayments from "@/components/payments/RequesterPayments";
import { useAuth } from "@/lib/auth";

// Staff requesters (role "user" and up). Viewers are read-only across the app,
// so they cannot raise payment requests (the API refuses the write too).
export default function PaymentRequestsPage() {
  const { hasRole } = useAuth();
  if (!hasRole("user")) {
    return (
      <div className="empty-state">
        Raising payment requests needs the &ldquo;user&rdquo; role or higher. Ask an admin for access.
      </div>
    );
  }
  return <RequesterPayments base="/api/payment-requests" />;
}
