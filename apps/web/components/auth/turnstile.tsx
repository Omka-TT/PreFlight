"use client";

import { useEffect, useRef, useState } from "react";

import { currentLocale, getMessages } from "@/lib/i18n";

/**
 * Cloudflare Turnstile — проверка «не робот» на входе, регистрации и сбросе пароля.
 * Токен проверяет Supabase Auth (Attack Protection, секретный ключ — в панели Supabase).
 * Без NEXT_PUBLIC_TURNSTILE_SITE_KEY виджета нет (локальная разработка). Скрипт Cloudflare
 * подключается напрямую, без пакета npm.
 */

interface TurnstileApi {
  render(element: HTMLElement, options: Record<string, unknown>): string;
  reset(widgetId: string): void;
  remove(widgetId: string): void;
}

declare global {
  interface Window {
    turnstile?: TurnstileApi;
  }
}

const SCRIPT_SRC = "https://challenges.cloudflare.com/turnstile/v0/api.js?render=explicit";
let loading: Promise<void> | null = null;

function loadScript(): Promise<void> {
  if (window.turnstile) return Promise.resolve();
  if (loading) return loading;
  loading = new Promise<void>((resolve, reject) => {
    const script = document.createElement("script");
    script.src = SCRIPT_SRC;
    script.async = true;
    script.onload = () => resolve();
    script.onerror = () => {
      loading = null;
      script.remove();
      reject(new Error("turnstile"));
    };
    document.head.appendChild(script);
  });
  return loading;
}

/** Ключ сайта Turnstile или null — тогда проверка выключена. */
export function turnstileSiteKey(): string | null {
  const key = process.env.NEXT_PUBLIC_TURNSTILE_SITE_KEY?.trim();
  return key ? key : null;
}

/**
 * round — номер попытки входа: токен одноразовый, при смене номера виджет выдаёт новый.
 */
export function Turnstile({
  siteKey,
  onToken,
  round,
}: {
  siteKey: string;
  onToken: (token: string | null) => void;
  round: number;
}) {
  const container = useRef<HTMLDivElement>(null);
  const widgetId = useRef<string | null>(null);
  const onTokenRef = useRef(onToken);
  const [failed, setFailed] = useState(false);

  useEffect(() => {
    onTokenRef.current = onToken;
  }, [onToken]);

  useEffect(() => {
    if (round > 0 && widgetId.current && window.turnstile) {
      window.turnstile.reset(widgetId.current);
    }
  }, [round]);

  useEffect(() => {
    let cancelled = false;
    loadScript()
      .then(() => {
        if (cancelled || !container.current || !window.turnstile) return;
        widgetId.current = window.turnstile.render(container.current, {
          sitekey: siteKey,
          theme: "dark",
          language: currentLocale() === "en" ? "en" : "ru",
          size: "flexible",
          callback: (token: string) => onTokenRef.current(token),
          "expired-callback": () => onTokenRef.current(null),
          "error-callback": () => onTokenRef.current(null),
        });
      })
      .catch(() => {
        if (!cancelled) setFailed(true);
      });
    return () => {
      cancelled = true;
      if (widgetId.current && window.turnstile) window.turnstile.remove(widgetId.current);
      widgetId.current = null;
    };
  }, [siteKey]);

  return (
    <div>
      <div ref={container} data-testid="turnstile" className="min-h-[65px]" />
      {failed ? (
        <p role="alert" className="text-danger text-xs">
          {getMessages().auth.errors.captchaLoadFailed}
        </p>
      ) : null}
    </div>
  );
}
