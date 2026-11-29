/** Sentry во фронтенде: что не уходит в отчёт и когда он выключен. */
import { describe, expect, it } from "vitest";

import { HIDDEN, scrubBreadcrumb, scrubEvent, scrubText, sentryOptions } from "@/lib/sentry-scrub";

describe("чистка событий Sentry", () => {
  it("токены в адресах, JWT и токен публичной ссылки", () => {
    const text = scrubText(
      "GET https://x.supabase.co/storage/v1/object/upload/sign/videos/a?token=abc " +
        "Bearer eyJhbGciOi.eyJzdWIiOi.c2ln /r/AbCdEfGhIjKlMnOpQrStUv",
    );
    expect(text).not.toContain("token=abc");
    expect(text).not.toContain("eyJhbGciOi");
    expect(text).not.toContain("AbCdEfGhIjKlMnOpQrStUv");
    expect(text).toContain(`/videos/a?${HIDDEN}`);
  });

  it("событие без тела, cookies, авторизации и почты", () => {
    const event = scrubEvent({
      request: {
        url: "http://localhost:3000/auth/callback?code=secret",
        data: "{}",
        cookies: { sb: "1" },
        headers: { Authorization: "Bearer x", Accept: "text/html" },
      },
      user: { id: "u1", email: "a@example.com", ip_address: "1.2.3.4" },
      extra: { email: "a@example.com", step: 2 },
    });
    expect(event.request).toEqual({
      url: `http://localhost:3000/auth/callback?${HIDDEN}`,
      headers: { Authorization: HIDDEN, Accept: "text/html" },
    });
    expect(event.user).toEqual({ id: "u1" });
    expect(event.extra).toEqual({ email: HIDDEN, step: 2 });
  });

  it("переходы и запросы без строки запроса", () => {
    const crumb = scrubBreadcrumb({
      category: "navigation",
      data: { from: "/auth/callback?code=1", to: "/r/AbCdEfGhIjKlMnOpQrStUv", "http.query": "x" },
    });
    expect(crumb.data).toEqual({ from: `/auth/callback?${HIDDEN}`, to: `/r/${HIDDEN}` });
  });

  it("без DSN выключено, по умолчанию только ошибки и без личных данных", () => {
    expect(sentryOptions({ dsn: "" })).toBeNull();
    expect(sentryOptions({ dsn: "off" })).toBeNull();
    const options = sentryOptions({
      dsn: "https://k@o1.ingest.sentry.io/2",
      tracesSampleRate: "x",
    });
    expect(options).toMatchObject({ sendDefaultPii: false, tracesSampleRate: 0 });
    expect(
      sentryOptions({ dsn: "https://k@o1.ingest.sentry.io/2", tracesSampleRate: "0.2" }),
    ).toMatchObject({ tracesSampleRate: 0.2 });
  });
});
