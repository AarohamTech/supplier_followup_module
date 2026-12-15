"use client";

import { api } from "@/lib/api";
import MyWorkloadView from "@/components/reports/MyWorkloadView";

/** Staff "My Workload" — the admin per-user Workload Report, only for the
 *  logged-in staff user (the server takes the user from the token). */
export default function StaffMyWorkloadPage() {
  return <MyWorkloadView load={api.myWorkload} exportUrl={api.myWorkloadExportUrl()} />;
}
