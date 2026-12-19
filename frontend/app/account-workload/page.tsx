"use client";

import AccountWorkload from "@/components/payments/AccountWorkload";
import { canProcessPayments, useAuth } from "@/lib/auth";

// Account Department logins + admins. The API enforces the same rule
// (get_account_processor); this only avoids showing a page of 403s.
export default function AccountWorkloadPage() {
  const { user } = useAuth();
  if (!canProcessPayments(user)) {
    return (
      <div className="empty-state">
        The Account Workload Report is available to the Account Department only.
      </div>
    );
  }
  return <AccountWorkload />;
}
