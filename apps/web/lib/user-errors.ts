import { getMessages } from "@/lib/i18n";

/**
 * Тексты ошибок для пользователя по стабильному коду с сервера.
 *
 * Сервер уже присылает переведённый текст без названий моделей, но экран берёт текст по
 * коду из своих словарей: так он совпадает с выбранным языком, даже если язык сменили
 * без перезагрузки, и техническая причина провайдера никогда не попадает на экран.
 * Неизвестный код — текст сервера как есть (он тоже переведён и проверен).
 */

const messages = getMessages();

/** Коды ошибок потока тренера (`code` события `error`). */
export type CoachErrorCode =
  | "timeout"
  | "network"
  | "unavailable"
  | "interrupted"
  | "overloaded"
  | "rate_limited"
  | "quota_exceeded"
  | "invalid_response"
  | "rejected"
  | "configuration"
  | "internal";

export function coachErrorText(code: string | undefined, serverMessage: string): string {
  const errors = messages.coach.errors;
  switch (code) {
    case "rate_limited":
    case "quota_exceeded":
      return errors.limit;
    case "invalid_response":
    case "rejected":
      return errors.noAnswer;
    case "interrupted":
      return errors.interrupted;
    case "unavailable":
    case "network":
    case "configuration":
    case "overloaded":
      return errors.unavailable;
    default:
      // timeout (срок ответа тренера), internal и неизвестные — свой текст сервера.
      return serverMessage;
  }
}

/** Причины, у которых свой заголовок и текст на экране «Проверка не удалась». */
export type AnalysisFailReason = "ai_unavailable" | "ai_rate_limited" | "analysis_failed";

export function isAnalysisFailReason(reason: unknown): reason is AnalysisFailReason {
  return (
    reason === "ai_unavailable" || reason === "ai_rate_limited" || reason === "analysis_failed"
  );
}

export function analysisFailure(reason: AnalysisFailReason): { title: string; text: string } {
  return messages.review.failed.reasons[reason];
}
