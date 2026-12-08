/** Возврат после входа через Google и по ссылке из письма: адрес без внутреннего хоста. */
import { NextRequest } from "next/server";
import { beforeEach, describe, expect, it, vi } from "vitest";

const exchange = vi.fn();
vi.mock("@/lib/supabase/server", () => ({
  createClient: async () => ({ auth: { exchangeCodeForSession: exchange } }),
}));

const { GET } = await import("@/app/auth/callback/route");
const { redirectToPath } = await import("@/lib/redirect-path");

// Так Next.js видит запрос внутри контейнера за Caddy (HOSTNAME=0.0.0.0, PORT=3000).
const INSIDE = "http://0.0.0.0:3000/auth/callback";

describe("возврат после входа (прод 07.12.2026: уходил на 0.0.0.0:3000/home)", () => {
  beforeEach(() => exchange.mockReset());

  it("успешный вход — на /home относительным адресом, без хоста контейнера", async () => {
    exchange.mockResolvedValue({ error: null });
    const response = await GET(new NextRequest(`${INSIDE}?code=abc`));
    expect(exchange).toHaveBeenCalledWith("abc");
    expect(response.status).toBe(307);
    expect(response.headers.get("location")).toBe("/home");
  });

  it("next — свой путь сохраняется (сброс пароля)", async () => {
    exchange.mockResolvedValue({ error: null });
    const response = await GET(new NextRequest(`${INSIDE}?code=abc&next=/auth/reset`));
    expect(response.headers.get("location")).toBe("/auth/reset");
  });

  it("чужой next и ошибка обмена кода не уводят наружу", async () => {
    exchange.mockResolvedValue({ error: null });
    const evil = await GET(new NextRequest(`${INSIDE}?code=abc&next=//evil.example`));
    expect(evil.headers.get("location")).toBe("/home");

    exchange.mockResolvedValue({ error: new Error("bad code") });
    const failed = await GET(new NextRequest(`${INSIDE}?code=abc`));
    expect(failed.headers.get("location")).toBe("/login?error=callback");

    const noCode = await GET(new NextRequest(INSIDE));
    expect(noCode.headers.get("location")).toBe("/login?error=callback");
    for (const response of [evil, failed, noCode]) {
      expect(response.headers.get("location")).not.toContain("0.0.0.0");
    }
  });

  it("redirectToPath принимает только свой путь", () => {
    for (const bad of ["https://evil.example", "//evil.example", "home", String.raw`/\evil`]) {
      expect(() => redirectToPath(bad)).toThrow();
    }
  });
});
