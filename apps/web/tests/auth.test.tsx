/** Вход, «Забыли пароль?», согласие и онбординг: безопасный переход и отрисовка. */
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import type { ReactNode } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it, vi } from "vitest";

import { isOnboarded } from "@/lib/onboarding";
import { safeNext } from "@/lib/safe-next";

vi.mock("next/navigation", () => ({
  useRouter: () => ({ replace: vi.fn(), refresh: vi.fn() }),
}));

function render(node: ReactNode, seed: (client: QueryClient) => void = () => undefined): string {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  seed(client);
  return renderToStaticMarkup(<QueryClientProvider client={client}>{node}</QueryClientProvider>);
}

describe("переход после входа по ссылке", () => {
  it("только свои пути, остальное — на /home", () => {
    expect(safeNext("/auth/reset")).toBe("/auth/reset");
    expect(safeNext(null)).toBe("/home");
    for (const value of [
      "//evil.example",
      "https://evil.example",
      String.raw`/\evil.example`,
      "home",
    ]) {
      expect(safeNext(value)).toBe("/home");
    }
  });
});

describe("отметка онбординга в токене", () => {
  it("только явное true в user_metadata", () => {
    expect(isOnboarded({ user_metadata: { onboarded: true } })).toBe(true);
    expect(isOnboarded({ user_metadata: { onboarded: "true" } })).toBe(false);
    expect(isOnboarded({ user_metadata: {} })).toBe(false);
    expect(isOnboarded({})).toBe(false);
  });
});

describe("экраны входа", () => {
  it("форма входа: Google, «Забыли пароль?», показать пароль", async () => {
    const { LoginForm } = await import("@/app/(auth)/login/login-form");
    const html = render(<LoginForm callbackFailed={false} />);
    expect(html).toContain("Войти через Google");
    expect(html).toContain("Забыли пароль?");
    expect(html).toContain('aria-label="Показать пароль"');
    expect(html).toContain('type="password"');
  });

  it("онбординг: первый шаг с согласием, если его ещё нет", async () => {
    const { OnboardingFlow } = await import("@/app/onboarding/onboarding-flow");
    const html = render(<OnboardingFlow />, (client) =>
      client.setQueryData(["me", "onboarding"], { terms_accepted: false }),
    );
    expect(html).toContain("Шаг 1 из 4");
    expect(html).toContain("Instagram Reels");
    expect(html).toContain("политику конфиденциальности");
    const accepted = render(<OnboardingFlow />, (client) =>
      client.setQueryData(["me", "onboarding"], { terms_accepted: true }),
    );
    expect(accepted).not.toContain("политику конфиденциальности");
  });

  it("новый пароль: два поля с «показать»", async () => {
    const { ResetForm } = await import("@/app/auth/reset/reset-form");
    const html = render(<ResetForm />);
    expect(html.match(/aria-label="Показать пароль"/g)).toHaveLength(2);
  });
});

describe("капча Turnstile", () => {
  it("без ключа сайта виджета нет, форма работает как раньше", async () => {
    vi.stubEnv("NEXT_PUBLIC_TURNSTILE_SITE_KEY", "");
    const { LoginForm } = await import("@/app/(auth)/login/login-form");
    const html = render(<LoginForm callbackFailed={false} />);
    expect(html).not.toContain('data-testid="turnstile"');
    vi.unstubAllEnvs();
  });

  it("с ключом виджет стоит в форме входа и регистрации", async () => {
    vi.stubEnv("NEXT_PUBLIC_TURNSTILE_SITE_KEY", "1x00000000000000000000AA");
    const { LoginForm } = await import("@/app/(auth)/login/login-form");
    expect(render(<LoginForm callbackFailed={false} />)).toContain('data-testid="turnstile"');
    expect(render(<LoginForm callbackFailed={false} initialMode="signUp" />)).toContain(
      'data-testid="turnstile"',
    );
    vi.unstubAllEnvs();
  });
});
