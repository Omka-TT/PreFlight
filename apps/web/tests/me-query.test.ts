import { QueryClient } from "@tanstack/react-query";
import { describe, expect, it, vi } from "vitest";

import type { ApiResult } from "@/lib/api-client";
import type { Me } from "@/lib/api-types";
import { ME_RETRY_COUNT, meQueryOptions, meRetryDelay } from "@/lib/me-query";

const USER_ID = "11111111-1111-4111-8111-111111111111";

const ME: Me = {
  id: USER_ID,
  email: "new-user@example.com",
  locale: "ru",
  plan: "free",
  onboarding_completed: false,
  terms_accepted: false,
  checks: {
    free_total: 3,
    free_left: 3,
    paid_active: false,
    paid_left: 0,
    paid_limit: 0,
    paid_ends_at: null,
    available: 3,
    free_max_video_sec: 90,
    paid_max_video_sec: 180,
  },
  usage: { period: "2026-11-01", minutes_used: 0, minutes_limit: 60 },
  upload_limits: {
    review_max_file_mb: 50,
    clipping_max_file_mb: 50,
    paid_max_file_mb: 200,
    allowed_content_types: ["video/mp4", "video/quicktime"],
  },
  limits_disabled: false,
};

const ok: ApiResult<Me> = { ok: true, data: ME };
const networkError: ApiResult<Me> = { ok: false, status: null, message: "сеть недоступна" };
const unauthorized: ApiResult<Me> = { ok: false, status: 401, message: "Токен не прошёл проверку" };

const noDelay = () => 0;

describe("запрос данных тарифа сразу после регистрации", () => {
  it("повторяет попытку, если сессия ещё не сохранена, и получает данные", async () => {
    const getAccessToken = vi
      .fn<() => Promise<string | null>>()
      .mockResolvedValueOnce(null)
      .mockResolvedValue("token");
    const fetchMe = vi.fn<(token: string) => Promise<ApiResult<Me>>>().mockResolvedValue(ok);

    const data = await new QueryClient().fetchQuery(
      meQueryOptions(USER_ID, { getAccessToken, fetchMe }, noDelay),
    );

    expect(data.usage.minutes_limit).toBe(60);
    expect(getAccessToken).toHaveBeenCalledTimes(2);
    expect(fetchMe).toHaveBeenCalledTimes(1);
    expect(fetchMe).toHaveBeenCalledWith("token");
  });

  it("повторяет попытку, если бэкенд не ответил или отклонил свежий токен", async () => {
    const getAccessToken = vi.fn<() => Promise<string | null>>().mockResolvedValue("token");
    const fetchMe = vi
      .fn<(token: string) => Promise<ApiResult<Me>>>()
      .mockResolvedValueOnce(networkError)
      .mockResolvedValueOnce(unauthorized)
      .mockResolvedValue(ok);

    const data = await new QueryClient().fetchQuery(
      meQueryOptions(USER_ID, { getAccessToken, fetchMe }, noDelay),
    );

    expect(data.plan).toBe("free");
    expect(fetchMe).toHaveBeenCalledTimes(3);
  });

  it("после исчерпания попыток завершается ошибкой, а не зависает", async () => {
    const getAccessToken = vi.fn<() => Promise<string | null>>().mockResolvedValue("token");
    const fetchMe = vi
      .fn<(token: string) => Promise<ApiResult<Me>>>()
      .mockResolvedValue(networkError);

    await expect(
      new QueryClient().fetchQuery(meQueryOptions(USER_ID, { getAccessToken, fetchMe }, noDelay)),
    ).rejects.toThrow("сеть недоступна");
    expect(fetchMe).toHaveBeenCalledTimes(1 + ME_RETRY_COUNT);
  });

  it("хранит данные разных пользователей под разными ключами", () => {
    const deps = { getAccessToken: vi.fn(), fetchMe: vi.fn() };

    expect(meQueryOptions("a", deps).queryKey).not.toEqual(meQueryOptions("b", deps).queryKey);
  });

  it("увеличивает паузу между попытками, но не больше 4 секунд", () => {
    expect(meRetryDelay(0)).toBe(500);
    expect(meRetryDelay(1)).toBe(1000);
    expect(meRetryDelay(10)).toBe(4000);
  });
});
