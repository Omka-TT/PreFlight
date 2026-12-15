import type { QueryClient } from "@tanstack/react-query";

import type { Billing, Payment } from "@/lib/api-types";

/**
 * Открытие платежа на странице «Тариф» (аудит b33a3b9, C2).
 *
 * Платёж на сервере — неизменяемый снимок предложения: другой тариф — новый платёж с новым
 * кодом. Поэтому каждое открытие окна оплаты спрашивает сервер заново (свой ключ запроса на
 * каждое открытие, без кеша между открытиями), запросы из вкладки уходят по очереди в порядке
 * выбора, а QR и «Я оплатил» показываются, только если платёж совпадает с выбранным
 * предложением целиком.
 */

export type Offer = Billing["offers"][number];

/** Ключ запроса страницы «Тариф» (GET /billing). */
export const BILLING_QUERY_KEY = "billing";
export type OfferKey = Offer["key"];

/** Платёж — снимок именно этого предложения: тариф, сумма, валюта, срок и лимит. */
export function paymentMatchesOffer(payment: Payment, offer: Offer): boolean {
  return (
    payment.plan === offer.plan &&
    Number(payment.amount) === Number(offer.price) &&
    payment.currency === offer.currency &&
    payment.days === offer.days &&
    payment.reviews === offer.reviews
  );
}

let queue: Promise<unknown> = Promise.resolve();

/**
 * Запросы открытия платежа из этой вкладки — строго по очереди. Иначе при быстром
 * переключении Creator → Pro поздний ответ на Creator мог бы прийти на сервер после Pro и
 * заменить платёж, который уже показан на экране.
 */
export function inOrder<T>(task: () => Promise<T>): Promise<T> {
  const run = queue.then(task, task);
  queue = run.catch(() => undefined);
  return run;
}

let openings = 0;

/** Номер открытия окна: у каждого открытия свой запрос, данные прошлого не показываются. */
export function nextOpening(): number {
  openings += 1;
  return openings;
}

export function openPaymentQueryKey(offer: OfferKey, opening: number) {
  return ["payment", "open", offer, opening] as const;
}

/**
 * Открытие — запись на сервере: в пределах одного открытия не повторяется (фокус, смена
 * языка), а после закрытия окна сразу забывается; ошибка — с кнопкой «Повторить».
 */
export const OPEN_PAYMENT_QUERY = {
  staleTime: Infinity,
  gcTime: 0,
  retry: false,
  refetchOnWindowFocus: false,
} as const;

/** Сервер ответил 409: платёж заменён, отправляется или уже у админа — нужны свежие данные. */
export class PaymentConflict extends Error {}

/** Платёж «на проверке», который видит эта вкладка (из ответа /billing), — для replaces. */
export function knownPaymentId(billing: Billing | undefined): string | null {
  return billing?.payment?.id ?? null;
}

/**
 * Открытый платёж становится тем, что видит вкладка: следующий выбор тарифа заменяет именно
 * его.
 */
export function rememberPayment(client: QueryClient, payment: Payment): void {
  client.setQueryData<Billing>([BILLING_QUERY_KEY], (current) =>
    current ? { ...current, payment } : current,
  );
}

/** Экран после «Я оплатил»: доставлено — ожидание решения, неизвестно — свой экран. */
export function stageAfterSubmit(payment: Payment): { kind: "waiting" } | { kind: "unknown" } {
  return payment.delivery === "unknown" ? { kind: "unknown" } : { kind: "waiting" };
}
