"use client";

import { Suspense } from "react";

import CallsWorkspace from "@/components/calls/CallsWorkspace";

const taskHref = (id: number) => `/eportal/tasks?task=${id}`;

export default function EmployeeCallsPage() {
  return (
    <Suspense>
      <CallsWorkspace taskHref={taskHref} />
    </Suspense>
  );
}
