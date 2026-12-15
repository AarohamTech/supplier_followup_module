"use client";

import { useEffect, useState } from "react";
import { useRouter } from "next/navigation";

import { Logo } from "@/components/brand/Logo";
import LoginHero from "@/components/login/LoginHero";
import { useAuth } from "@/lib/auth";
import { api } from "@/lib/api";
import type { CompanyBrief } from "@/lib/types";

import s from "./login.module.css";

/** Hariom Tech YouTube channel with H-Connect training videos. */
const TRAINING_VIDEOS_URL = "https://www.youtube.com/@hariomtech-j9757m";

// Small stroke icons for the form (Lucide-style, 24px grid).
const ICONS = {
  user: <><circle cx="12" cy="8" r="4" /><path d="M20 21a8 8 0 0 0-16 0" /></>,
  lock: <><rect x="3" y="11" width="18" height="11" rx="2" /><path d="M7 11V7a5 5 0 0 1 10 0v4" /></>,
  eye: <><path d="M2 12s3.5-7 10-7 10 7 10 7-3.5 7-10 7S2 12 2 12z" /><circle cx="12" cy="12" r="3" /></>,
  eyeOff: <><path d="M9.88 9.88a3 3 0 1 0 4.24 4.24" /><path d="M10.73 5.08A10.43 10.43 0 0 1 12 5c7 0 10 7 10 7a13.16 13.16 0 0 1-1.67 2.68" /><path d="M6.61 6.61A13.53 13.53 0 0 0 2 12s3 7 10 7a9.74 9.74 0 0 0 5.39-1.61" /><line x1="2" x2="22" y1="2" y2="22" /></>,
  arrow: <><path d="M5 12h14" /><path d="m12 5 7 7-7 7" /></>,
  alert: <><circle cx="12" cy="12" r="10" /><line x1="12" x2="12" y1="8" y2="12" /><line x1="12" x2="12.01" y1="16" y2="16" /></>,
  info: <><circle cx="12" cy="12" r="10" /><path d="M12 16v-4" /><path d="M12 8h.01" /></>,
};
function Icon({ name, className }: { name: keyof typeof ICONS; className?: string }) {
  return (
    <svg className={className} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth={2} strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
      {ICONS[name]}
    </svg>
  );
}

export default function LoginPage() {
  const { login } = useAuth();
  const router = useRouter();

  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [submitting, setSubmitting] = useState(false);

  const [companies, setCompanies] = useState<CompanyBrief[]>([]);
  const [companyCode, setCompanyCode] = useState<string>("");

  // Load the selectable companies (open endpoint) for the picker.
  useEffect(() => {
    let alive = true;
    api
      .listCompanies()
      .then((rows) => {
        if (!alive) return;
        setCompanies(rows);
        const preferred = rows.find((c) => c.theme === "red") ?? rows[0];
        if (preferred) setCompanyCode(preferred.code);
      })
      .catch(() => {
        /* picker just won't show; login still works with the default company */
      });
    return () => {
      alive = false;
    };
  }, []);

  // Preview the selected company's theme on <html> while on the login screen.
  useEffect(() => {
    if (typeof document === "undefined" || !companyCode) return;
    document.documentElement.setAttribute("data-company", companyCode);
  }, [companyCode]);

  const selected = companies.find((c) => c.code === companyCode) ?? null;
  const tone = selected?.theme === "blue" ? "blue" : "red";
  const selectedIndex = Math.max(0, companies.findIndex((c) => c.code === companyCode));

  // UI-only state (no effect on sign-in)
  const [showPassword, setShowPassword] = useState(false);
  const [forgotOpen, setForgotOpen] = useState(false);

  const onSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setError(null);
    setSubmitting(true);
    try {
      await login(email.trim(), password, companyCode || undefined);
      router.replace("/");
    } catch (err) {
      setError((err as Error).message || "Login failed");
      setSubmitting(false);
    }
  };

  return (
    <div className={s.page} data-tone={tone}>
      <LoginHero tone={tone} />

      <section className={s.panel}>
        <div className={s.aurora} aria-hidden="true" />
        <div className={s.card}>
          <div className={`${s.logos} ${s.rise}`} style={{ "--i": 0 } as React.CSSProperties}>
            {/* eslint-disable-next-line @next/next/no-img-element */}
            <img src="/zanvar-logo.png" alt="Zanvar Group" />
            <i aria-hidden="true" />
            {/* eslint-disable-next-line @next/next/no-img-element */}
            <img src="/brand/hariom-mark-noborder.png" alt="Hariom Tech" />
          </div>

          <div className={`${s.head} ${s.rise}`} style={{ "--i": 1 } as React.CSSProperties}>
            <div className={s.eyebrow}>Supplier Follow-up Agent</div>
            <h1>Welcome back</h1>
            <p>Sign in to your H-Connect account.</p>
          </div>

          <form onSubmit={onSubmit} className={s.rise} style={{ "--i": 2 } as React.CSSProperties}>
            {companies.length > 1 && (
              <div className={s.group}>
                <span className={s.label} id="login-company">Company</span>
                <div
                  className={s.seg}
                  role="radiogroup"
                  aria-labelledby="login-company"
                  style={{ "--n": companies.length, "--i": selectedIndex } as React.CSSProperties}
                >
                  <span className={s.segInd} aria-hidden="true" />
                  {companies.map((c) => (
                    <button
                      key={c.code}
                      type="button"
                      role="radio"
                      aria-checked={c.code === companyCode}
                      onClick={() => setCompanyCode(c.code)}
                    >
                      {c.theme === "red" ? (
                        // eslint-disable-next-line @next/next/no-img-element
                        <img src="/brand/hariom-mark.png" alt="" />
                      ) : (
                        <span className={s.dot} />
                      )}
                      <span>{c.display_name}</span>
                    </button>
                  ))}
                </div>
              </div>
            )}

            <div className={s.group}>
              <label className={s.label} htmlFor="login-user">Email or username</label>
              <div className={s.field}>
                <Icon name="user" className={s.lead} />
                <input
                  id="login-user"
                  type="text"
                  required
                  autoFocus
                  autoComplete="username"
                  value={email}
                  onChange={(e) => setEmail(e.target.value)}
                  placeholder="you@example.com or PRAMOD"
                />
              </div>
            </div>

            <div className={s.group}>
              <div className={s.row}>
                <label className={s.label} htmlFor="login-password">Password</label>
                <button
                  type="button"
                  className={s.forgot}
                  aria-expanded={forgotOpen}
                  aria-controls="login-forgot-note"
                  onClick={() => setForgotOpen((o) => !o)}
                >
                  Forgot password?
                </button>
              </div>
              <div className={s.field}>
                <Icon name="lock" className={s.lead} />
                <input
                  id="login-password"
                  type={showPassword ? "text" : "password"}
                  required
                  autoComplete="current-password"
                  value={password}
                  onChange={(e) => setPassword(e.target.value)}
                  placeholder="Password"
                />
                <button
                  type="button"
                  className={s.eye}
                  aria-label={showPassword ? "Hide password" : "Show password"}
                  aria-pressed={showPassword}
                  onClick={() => setShowPassword((v) => !v)}
                >
                  <Icon name={showPassword ? "eyeOff" : "eye"} />
                </button>
              </div>
              <div id="login-forgot-note" className={`${s.note} ${forgotOpen ? s.noteOpen : ""}`}>
                <div>
                  <div className={s.noteBox} role="note">
                    <Icon name="info" />
                    <span>
                      <b>Ask your H-Connect administrator to reset it.</b> If your account has an email
                      address, the new password is emailed to you, and you&apos;ll be asked to change it
                      when you sign in.
                    </span>
                  </div>
                </div>
              </div>
            </div>

            {error && (
              <div key={error} className={s.err} role="alert">
                <Icon name="alert" />
                <span>{error}</span>
              </div>
            )}

            <button type="submit" disabled={submitting} className={s.btn}>
              {submitting && <Logo size={18} animated />}
              <span>{submitting ? "Signing in..." : "Sign in"}</span>
              {!submitting && <Icon name="arrow" className={s.arrow} />}
            </button>
          </form>

          <a
            href={TRAINING_VIDEOS_URL}
            target="_blank"
            rel="noopener noreferrer"
            className={`${s.videos} ${s.rise}`}
            style={{ "--i": 3 } as React.CSSProperties}
            aria-label="Watch H-Connect training videos on YouTube (opens in a new tab)"
          >
            <svg viewBox="0 0 28 20" width="24" height="17" aria-hidden="true">
              <rect width="28" height="20" rx="5" fill="#FF0000" />
              <path d="M11 5.5v9l8-4.5z" fill="#fff" />
            </svg>
            <span>Watch training videos</span>
          </a>

          <div className={`${s.powered} ${s.rise}`} style={{ "--i": 3 } as React.CSSProperties}>
            <Logo size={14} />
            Built by <b>Harmony</b>
          </div>
        </div>
      </section>
    </div>
  );
}
