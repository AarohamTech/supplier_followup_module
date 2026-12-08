export type HeroTone = "red" | "blue";

export interface LoginHeroHandle {
  /** Ease the hero colour to the selected company's theme. */
  setTone(tone: HeroTone): void;
  /** Stop the animation and release every GPU resource. */
  dispose(): void;
}

/**
 * Start the login hero animation on `canvas`, sized to `stage`.
 * Resolves to `null` if `signal` aborts first; rejects if WebGL is unavailable.
 */
export function startLoginHero(opts: {
  canvas: HTMLCanvasElement;
  stage: HTMLElement;
  accentEl?: HTMLElement | null;
  tone?: HeroTone;
  signal?: AbortSignal;
}): Promise<LoginHeroHandle | null>;
