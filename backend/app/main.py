from contextlib import asynccontextmanager
import logging
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from fastapi import Depends

from .core.config import settings
from .core.deps import (
    get_current_employee,
    get_current_staff,
    get_current_supplier,
    get_current_user,
    require_admin,
    require_role,
    require_writer_for_writes,
)
from .core.logging import setup_logging
from .core.schema_evolve import drop_cross_company_fks, ensure_columns, relax_users_email_unique
from .core.tenant_middleware import TenantMiddleware
from .database import Base, engine, ensure_schema, SessionLocal
from .routers import commitment_approvals
from .routers import po_approvals
from .routers import payment_requests
from .routers import (
    ai,
    ai_insights,
    attachments,
    auth,
    customer_mails,
    procurement,
    suppliers,
    supplier_emails,
    mail_drafts,
    mail_history,
    mail_log,
    communication,
    communication_hub,
    users,
    webhooks,
    po_followups,
    asns,
    portal,
    employee_portal,
    eportal_hub,
    eportal_asns,
    eportal_mails,
    eportal_manage,
    notifications,
    reports,
    supplier_accounts,
    employee_accounts,
    supplier_assignments,
    po_view,
    po_ack,
    bridge,
    bridge_calls,
    calls,
    me_calls,
    me_tasks,
    settings as settings_router,
)
from .scheduler import register_all_specs, start_scheduler, stop_scheduler
from .services import company_service
from . import seed as seed_module

log = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI):
    setup_logging("DEBUG" if settings.DEBUG else "INFO")
    # Heavy DB bootstrap (schema + seed). Skip on serverless (RUN_STARTUP_INIT=false)
    # where it would run on every cold start — run it once out-of-band instead.
    if settings.RUN_STARTUP_INIT:
        try:
            ensure_schema()
        except Exception:  # noqa: BLE001
            log.exception("Schema bootstrap failed (continuing)")
        Base.metadata.create_all(bind=engine)
        try:
            changes = ensure_columns(engine)
            if changes:
                log.info("Schema evolve added columns: %s", ", ".join(changes))
            drop_cross_company_fks(engine)
            relax_users_email_unique(engine)
        except Exception:  # noqa: BLE001
            log.exception("Schema evolve failed (continuing)")
        # pgvector knowledge store (Postgres only; no-op + safe on SQLite).
        if settings.RAG_ENABLED:
            try:
                from .services import vector_store

                vector_store.ensure_store()
            except Exception:  # noqa: BLE001
                log.exception("Vector store init failed (continuing; RAG degraded)")
        try:
            result = seed_module.run()
            log.info("Seed result: %s", result)
        except Exception:  # noqa: BLE001
            log.exception("Seed failed (continuing)")
        try:
            with SessionLocal() as _cdb:
                company_service.seed_companies(_cdb)
                company_service.refresh_cache(_cdb)
        except Exception:  # noqa: BLE001
            log.exception("Company registry seed/cache failed (continuing)")
        try:
            with SessionLocal() as _sdb:
                created = seed_module.ensure_company_schemas(_sdb)
                if created:
                    log.info("Ensured company schemas: %s", ", ".join(created))
        except Exception:  # noqa: BLE001
            log.exception("Company schema creation failed (continuing)")
        # PO release gate: switch on once per company schema before any CRM sync.
        try:
            from .core.tenant import use_company
            from .services import po_release_service

            with SessionLocal() as _gdb:
                schemas = ["public"] + [
                    c.schema_name for c in company_service.list_active(_gdb)
                    if c.schema_name and c.schema_name != "public"
                ]
            for _schema in schemas:
                with use_company(_schema), SessionLocal() as _gdb:
                    po_release_service.ensure_gate_ready(_gdb)
        except Exception:  # noqa: BLE001
            log.exception("PO release gate init failed (continuing)")
        # PO cancel: lines left PENDING by the old single-PO flow get a RequestId
        # so they can be resent and decided by the ERP (idempotent).
        try:
            from .core.tenant import use_company
            from .services import po_cancel_service

            with SessionLocal() as _gdb:
                schemas = ["public"] + [
                    c.schema_name for c in company_service.list_active(_gdb)
                    if c.schema_name and c.schema_name != "public"
                ]
            for _schema in schemas:
                with use_company(_schema), SessionLocal() as _gdb:
                    po_cancel_service.adopt_legacy_pending(_gdb)
        except Exception:  # noqa: BLE001
            log.exception("PO cancel legacy adoption failed (continuing)")
    else:
        log.info("RUN_STARTUP_INIT=false — skipping schema/seed bootstrap")
    # Load the company registry cache UNCONDITIONALLY so the tenant middleware can
    # resolve company→schema even when the heavy bootstrap is skipped (serverless,
    # RUN_STARTUP_INIT=false). Without this, an empty cache would silently resolve
    # every company to the default schema (a cross-tenant read/write hole).
    # Read-only + fail-safe; requires companies to have been seeded once (above, or
    # out-of-band on serverless).
    try:
        with SessionLocal() as _rcdb:
            company_service.refresh_cache(_rcdb)
    except Exception:  # noqa: BLE001
        log.exception("Company registry cache load failed (continuing)")
    try:
        register_all_specs()
    except Exception:  # noqa: BLE001
        log.exception("Engine job registration failed (continuing)")
    try:
        start_scheduler()
    except Exception:  # noqa: BLE001
        log.exception("Scheduler start failed (continuing)")
    try:
        yield
    finally:
        stop_scheduler()


app = FastAPI(title=settings.APP_NAME, lifespan=lifespan)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.CORS_ORIGINS,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Resolve the active company (schema) per request from the JWT company claim.
app.add_middleware(TenantMiddleware)

# Open routers (no session auth): login, machine-to-machine webhooks, and the
# ZanFlow bridge. The last two are not open in any meaningful sense — both are
# guarded at the router level by the shared secret in WEBHOOK_SECRET, which
# fails closed when it is unset. They sit here because their callers are other
# systems, which have no session to present.
app.include_router(auth.router)
app.include_router(webhooks.router)
app.include_router(bridge.router)
# Call Recording Sync pushes each recorded call here (own shared secret,
# CALLSYNC_WEBHOOK_SECRET; fails closed when unset).
app.include_router(bridge_calls.router)
# The phone app (callsync) and other apps that use H-Connect logins: the
# caller's own tasks, badge summary and recorded calls (staff and employee
# accounts; the user comes only from the bearer token).
app.include_router(me_tasks.router)
app.include_router(me_calls.router)
# Recorded calls for the Calls page: staff and employee logins (own calls only,
# managers/admins all); suppliers refused. Read-only.
app.include_router(calls.router)
# PO acknowledgement link from follow-up mails: public, guarded by the HMAC-signed
# token in the URL (company schema comes from the token, not a session).
app.include_router(po_ack.public_router)
# Supplier portal "Acknowledge PO" button (supplier session required per route).
app.include_router(po_ack.portal_router, dependencies=[Depends(get_current_supplier)])

# Admin-only user management (guards itself at the router level).
app.include_router(users.router)
# Admin-only supplier-login management (guards itself at the router level).
app.include_router(supplier_accounts.router)
# Admin-only employee-login management (guards itself at the router level).
app.include_router(employee_accounts.router)
# Admin-only Purchase Orders view (all POs + detail + cancel; guards itself).
app.include_router(po_view.router)

# All business routers: reads open to any logged-in user; writes require user+
# (viewer is read-only). Send/approve-style endpoints add require_manager on the
# route itself. See docs/progress.md for the permission matrix.
_rbac = [Depends(require_writer_for_writes)]
app.include_router(procurement.router, dependencies=_rbac)
app.include_router(commitment_approvals.router, dependencies=_rbac)
app.include_router(po_approvals.router, dependencies=_rbac)
app.include_router(attachments.router, dependencies=_rbac)
app.include_router(suppliers.router, dependencies=_rbac)
app.include_router(supplier_emails.router, dependencies=_rbac)
app.include_router(mail_drafts.router, dependencies=_rbac)
app.include_router(mail_history.router, dependencies=_rbac)
app.include_router(mail_log.router)
app.include_router(communication.router, dependencies=_rbac)
app.include_router(communication.tasks_router, dependencies=_rbac)
app.include_router(communication_hub.router, dependencies=_rbac)
app.include_router(customer_mails.router, dependencies=_rbac)
app.include_router(po_followups.router, dependencies=_rbac)
app.include_router(supplier_assignments.router, dependencies=_rbac)
app.include_router(settings_router.router, dependencies=_rbac)
# Payment requests raised by staff (own requests only; viewers read-only).
app.include_router(payment_requests.router, dependencies=_rbac)

# Account Workload Report: Account Department logins (role `account`) + admin.
# Guards itself at the router level (get_account_processor) — reads included.
app.include_router(payment_requests.account_router)

# Admin-only workload reports (per-user / per-supplier / overall rollups).
# Workload Report (read-only): staff users, managers and admins. Viewers,
# employee-portal and supplier logins stay out.
app.include_router(reports.router, dependencies=[Depends(require_role("user"))])

# AI assistant + insights: available to any logged-in *staff* user (incl. viewers).
# Write/heavy actions inside add their own require_writer / require_manager.
app.include_router(ai.router, dependencies=[Depends(get_current_staff)])
app.include_router(ai_insights.router, dependencies=[Depends(get_current_staff)])

# Internal staff view of ASNs (shipments suppliers submit). Staff-only via _rbac.
app.include_router(asns.router, dependencies=_rbac)

# Supplier portal surface: scoped to the logged-in supplier account.
app.include_router(portal.router, dependencies=[Depends(get_current_supplier)])

# Employee portal surface: scoped to the logged-in employee account (own POs).
app.include_router(employee_portal.router, dependencies=[Depends(get_current_employee)])
# Commitment-date approvals (employee side).
app.include_router(commitment_approvals.eportal_router, dependencies=[Depends(get_current_employee)])
app.include_router(po_approvals.eportal_router, dependencies=[Depends(get_current_employee)])

# Employee-scoped Communication Hub: mirrors the staff hub endpoint-for-endpoint
# but every payload is scoped to the employee's owned POs (own-PO security boundary).
app.include_router(eportal_hub.router, dependencies=[Depends(get_current_employee)])

# Employee-scoped shipments + customer mails (own-PO / allocated-to-me only).
app.include_router(eportal_asns.router, dependencies=[Depends(get_current_employee)])
app.include_router(eportal_mails.router, dependencies=[Depends(get_current_employee)])
# Supplier Assignment + Email Master for employees; each route also checks the
# employee's per-screen permission flag (granted by default).
app.include_router(eportal_manage.router, dependencies=[Depends(get_current_employee)])
# Payment requests raised by employee-portal logins (own POs / own requests only).
app.include_router(payment_requests.eportal_router, dependencies=[Depends(get_current_employee)])

# In-app notifications: available to ANY logged-in user (staff or supplier).
app.include_router(notifications.router, dependencies=[Depends(get_current_user)])


@app.get("/")
def root():
    return {"app": settings.APP_NAME, "status": "ok", "docs": "/docs"}


@app.get("/healthz")
def healthz():
    return {"ok": True}
