"use client";

import { useEffect, useRef } from "react";

import { Logo } from "@/components/brand/Logo";
import type { HeroTone, LoginHeroHandle } from "./hero-scene";
import s from "./LoginHero.module.css";

// Left half of the login screen: the animated Earth ⇄ Zanvar / Hariom formation.
// Purely decorative (aria-hidden). The Three.js scene is loaded on the client only,
// after mount; until then — or if WebGL is unavailable — a static gradient shows.
export default function LoginHero({ tone }: { tone: HeroTone }) {
  const stageRef = useRef<HTMLElement>(null);
  const canvasRef = useRef<HTMLCanvasElement>(null);
  const accentRef = useRef<HTMLElement>(null);
  const heroRef = useRef<LoginHeroHandle | null>(null);
  const toneRef = useRef<HeroTone>(tone);

  useEffect(() => {
    const stage = stageRef.current, canvas = canvasRef.current;
    if (!stage || !canvas) return;
    const ctrl = new AbortController();
    import("./hero-scene")
      .then(({ startLoginHero }) =>
        startLoginHero({ canvas, stage, accentEl: accentRef.current, tone: toneRef.current, signal: ctrl.signal }),
      )
      .then((hero) => {
        if (!hero) return;
        if (ctrl.signal.aborted) { hero.dispose(); return; }
        heroRef.current = hero;
        hero.setTone(toneRef.current);   // the company may have loaded while the scene was building
      })
      .catch(() => {
        /* no WebGL (or the scene failed to build): the static backdrop stays */
      });
    return () => {
      ctrl.abort();
      heroRef.current?.dispose();
      heroRef.current = null;
    };
  }, []);

  useEffect(() => {
    toneRef.current = tone;
    heroRef.current?.setTone(tone);
  }, [tone]);

  return (
    <section ref={stageRef} className={s.stage} aria-hidden="true">
      <canvas ref={canvasRef} className={s.gl} />
      <div className={s.top}>
        <div className={s.brand}>
          <Logo size={26} className={s.brandMark} />
          H-Connect
        </div>
        <div className={s.live}>
          <i />
          Follow-up agent online
        </div>
      </div>
      <div className={s.spacer} />
      <div className={s.copy}>
        <div className={s.product}>H-Connect</div>
        <h2>
          Every purchase order, <em ref={accentRef}>followed through.</em>
        </h2>
        <p>Supplier replies, follow-ups, risk signals and shipments for Zanvar Group, in one control tower.</p>
      </div>
      <div className={s.foot}>Zanvar Group × Hariom Tech · Built by Harmony</div>
    </section>
  );
}
