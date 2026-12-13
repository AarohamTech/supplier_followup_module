"use client";

import { useMemo } from "react";

import { useStore } from "@/lib/store";
import { useAuth } from "@/lib/auth";
import api from "@/lib/api";
import EmailMasterView, { type EmailMasterAdapter } from "@/components/emails/EmailMasterView";

export default function Page() {
  const reloadStore = useStore((s) => s.loadSuppliers);
  const { hasRole } = useAuth();
  // Email Master: user, manager and admin all have full access (same as admin).
  const canManage = hasRole("user");

  const adapter = useMemo<EmailMasterAdapter>(
    () => ({
      listSuppliers: () => api.listSuppliers(),
      listMappings: () => api.listSupplierEmails(),
      create: (body) => api.createSupplierEmail(body),
      update: (id, body) => api.updateSupplierEmail(id, body),
      remove: (id) => api.deleteSupplierEmail(id),
    }),
    [],
  );

  return (
    <EmailMasterView
      adapter={adapter}
      // user / manager / admin: add, edit, delete, supplier logins and change
      // log (backend enforces the same). Viewers stay read-only.
      permissions={{
        canAdd: canManage,
        canEdit: canManage,
        canDelete: canManage,
        canManageLogins: canManage,
        canViewAudit: canManage,
      }}
      // Other staff pages read mappings from the shared store; keep it in sync.
      onChanged={reloadStore}
    />
  );
}
