/**
 * Пройден ли онбординг — по отметке в user_metadata токена: закрытая часть решает это без
 * запроса к API. Источник истины — profiles.onboarding_completed (пишет API); отметку
 * ставит страница онбординга после ответа API. Её можно подделать, но это только навигация:
 * согласие и ответы хранятся на бэкенде.
 */
export const ONBOARDED_FLAG = "onboarded";

export function isOnboarded(claims: Record<string, unknown>): boolean {
  const metadata = claims.user_metadata;
  return (
    typeof metadata === "object" &&
    metadata !== null &&
    (metadata as Record<string, unknown>)[ONBOARDED_FLAG] === true
  );
}

export const PLATFORMS = ["tiktok", "youtube_shorts", "instagram_reels"] as const;
export const NICHES = [
  "games",
  "education",
  "beauty",
  "business",
  "humor",
  "travel",
  "food",
  "sport",
  "other",
] as const;
export const GOALS = ["first_followers", "more_views", "better_quality", "sales", "try"] as const;
