"use client";

import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useState,
} from "react";
import type { AuthUser, CompanyBrief, Role } from "./types";
import { api } from "./api";
import { getToken, setToken, TOKEN_KEY } from "./auth-token";

// "account" has exactly the same rank (and so the same access) as "user".
const ROLE_RANK: Record<Role, number> = { viewer: 1, user: 2, account: 2, manager: 3, admin: 4 };

export function roleAtLeast(role: Role | "supplier" | "employee" | undefined | null, minimum: Role): boolean {
  if (!role) return false;
  return (ROLE_RANK[role as Role] ?? 0) >= (ROLE_RANK[minimum] ?? 0);
}

/** Employee-portal login: has an emp_code and is NOT on the staff role ladder.
 *  An employee login promoted to viewer/user/manager/admin is a staff account. */
export function isEmployeeAccount(
  u: { emp_code?: string | null; supplier_id?: number | null; role?: string | null } | null | undefined,
): boolean {
  return !!u && u.supplier_id == null && u.emp_code != null && !(u.role != null && u.role in ROLE_RANK);
}

/** May open the Account Workload Report (verify / approve / pay): the "account"
 *  role and admins. Mirrors the API guard `get_account_processor`. */
export function canProcessPayments(u: { supplier_id?: number | null; role?: string | null } | null | undefined): boolean {
  return !!u && u.supplier_id == null && (u.role === "account" || u.role === "admin");
}

const COMPANY_KEY = "active_company";

function loadCompany(): CompanyBrief | null {
  if (typeof window === "undefined") return null;
  try {
    const raw = localStorage.getItem(COMPANY_KEY);
    return raw ? (JSON.parse(raw) as CompanyBrief) : null;
  } catch {
    return null;
  }
}

function persistCompany(company: CompanyBrief | null): void {
  if (typeof window === "undefined") return;
  try {
    if (company) localStorage.setItem(COMPANY_KEY, JSON.stringify(company));
    else localStorage.removeItem(COMPANY_KEY);
  } catch {
    /* private mode — non-fatal */
  }
}

/** Apply the active company to <html data-company> so the CSS-variable theme swaps. */
function applyCompany(company: CompanyBrief | null): void {
  if (typeof document === "undefined") return;
  const el = document.documentElement;
  if (company?.code) el.setAttribute("data-company", company.code);
  else el.removeAttribute("data-company");
}

interface AuthState {
  user: AuthUser | null;
  company: CompanyBrief | null;
  loading: boolean;
  login: (identifier: string, password: string, company?: string) => Promise<void>;
  switchCompany: (code: string) => Promise<void>;
  logout: () => void;
  refresh: () => Promise<void>;
  hasRole: (minimum: Role) => boolean;
}

const AuthContext = createContext<AuthState | null>(null);

export function AuthProvider({ children }: { children: React.ReactNode }) {
  const [user, setUser] = useState<AuthUser | null>(null);
  const [company, setCompany] = useState<CompanyBrief | null>(null);
  const [loading, setLoading] = useState(true);

  const setActiveCompany = useCallback((c: CompanyBrief | null) => {
    setCompany(c);
    persistCompany(c);
    applyCompany(c);
  }, []);

  const refresh = useCallback(async () => {
    if (!getToken()) {
      setUser(null);
      setLoading(false);
      return;
    }
    try {
      const me = await api.me();
      setUser(me);
      const stored = loadCompany();
      setCompany(stored);
      applyCompany(stored);
    } catch {
      setToken(null);
      setUser(null);
      // Clear the active company too, so a dropped session doesn't leave a stale
      // company theme (e.g. blue) applied on the login screen.
      setCompany(null);
      persistCompany(null);
      applyCompany(null);
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void refresh();
  }, [refresh]);

  // One login per browser: the token lives in localStorage, shared by every
  // tab. When another tab logs in as someone else (e.g. a supplier portal
  // account) or logs out, this tab would keep showing the old screens while
  // its API calls go out as the new account ("403 Internal endpoint — not
  // available to portal accounts"). Reload so the tab shows who is logged in.
  useEffect(() => {
    const onStorage = (e: StorageEvent) => {
      if (e.key === TOKEN_KEY && e.oldValue !== e.newValue) window.location.reload();
    };
    window.addEventListener("storage", onStorage);
    return () => window.removeEventListener("storage", onStorage);
  }, []);

  const login = useCallback(
    async (identifier: string, password: string, companyCode?: string) => {
      const res = await api.login(identifier, password, companyCode);
      setToken(res.access_token);
      setUser(res.user);
      setActiveCompany(res.company ?? null);
    },
    [setActiveCompany],
  );

  const switchCompany = useCallback(
    async (code: string) => {
      const res = await api.switchCompany(code);
      setToken(res.access_token);
      setUser(res.user);
      setActiveCompany(res.company ?? null);
    },
    [setActiveCompany],
  );

  const logout = useCallback(() => {
    setToken(null);
    setUser(null);
    setActiveCompany(null);
    if (typeof window !== "undefined") window.location.href = "/login";
  }, [setActiveCompany]);

  const hasRole = useCallback((minimum: Role) => roleAtLeast(user?.role, minimum), [user]);

  const value = useMemo<AuthState>(
    () => ({ user, company, loading, login, switchCompany, logout, refresh, hasRole }),
    [user, company, loading, login, switchCompany, logout, refresh, hasRole],
  );

  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}

export function useAuth(): AuthState {
  const ctx = useContext(AuthContext);
  if (!ctx) throw new Error("useAuth must be used within <AuthProvider>");
  return ctx;
}
