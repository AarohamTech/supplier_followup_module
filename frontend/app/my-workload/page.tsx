"use client";

import { api } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import MyWorkloadView from "@/components/reports/MyWorkloadView";
import WorkloadReportView from "@/components/reports/WorkloadReportView";

/** Staff "My Workload".
 *  - Managers and admins: their personal workload page (unchanged).
 *  - Users (and the same-rank `account` role): the Workload Report layout —
 *    Overview / By user / By supplier / By customer — filled with only their
 *    own data. The server scopes it from the token, so a user can never load
 *    another employee's workload. */
export default function StaffMyWorkloadPage() {
  const { loading, hasRole } = useAuth();
  if (loading) return null;
  if (hasRole("manager")) {
    return <MyWorkloadView load={api.myWorkload} exportUrl={api.myWorkloadExportUrl()} />;
  }
  return (
    <WorkloadReportView
      title="My Workload"
      description="Your own POs, tasks, suppliers and customers — click any row for the detailed report."
    />
  );
}
