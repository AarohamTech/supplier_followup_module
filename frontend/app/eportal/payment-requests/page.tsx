"use client";

import RequesterPayments from "@/components/payments/RequesterPayments";

// Employee-portal requesters: own POs and own requests only (enforced by the API).
export default function EportalPaymentRequestsPage() {
  return <RequesterPayments base="/api/eportal/payment-requests" />;
}
