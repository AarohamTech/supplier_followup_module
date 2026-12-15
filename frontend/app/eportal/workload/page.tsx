"use client";

import { api } from "@/lib/api";
import MyWorkloadView from "@/components/reports/MyWorkloadView";

/** Employee "My Workload" — scoped to the logged-in employee (server-side). */
export default function EmployeeWorkloadPage() {
  return <MyWorkloadView load={api.eportalWorkload} exportUrl={api.eportalWorkloadExportUrl()} />;
}
