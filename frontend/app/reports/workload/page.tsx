"use client";

import { useEffect } from "react";
import { useRouter } from "next/navigation";

import { useAuth } from "@/lib/auth";
import WorkloadReportView from "@/components/reports/WorkloadReportView";

/** Whole-company Workload Report — managers and admins only. A `user` (or
 *  `account`) has the same report for their own data under My Workload, so
 *  they are sent there (the API scopes their data either way). */
export default function WorkloadReportPage() {
  const router = useRouter();
  const { user, loading, hasRole } = useAuth();
  const isManager = hasRole("manager");
  const sendToMine = !loading && !!user && hasRole("user") && !isManager;

  useEffect(() => {
    if (sendToMine) router.replace("/my-workload");
  }, [sendToMine, router]);

  if (loading || sendToMine) return null;
  return <WorkloadReportView />;
}
