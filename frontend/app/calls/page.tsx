"use client";

import { Suspense } from "react";

import CallsWorkspace from "@/components/calls/CallsWorkspace";

const taskHref = (id: number) => `/tasks?task=${id}`;

export default function CallsPage() {
  return (
    <Suspense>
      <CallsWorkspace taskHref={taskHref} />
    </Suspense>
  );
}
