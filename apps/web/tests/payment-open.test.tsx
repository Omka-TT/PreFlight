/** Окно оплаты на странице «Тариф» всегда показывает платёж с сервера (аудит b33a3b9, C2). */
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";

import type { Payment } from "@/lib/api-types";
import {
  BILLING_QUERY_KEY,
  inOrder,
  knownPaymentId,
  nextOpening,
  OPEN_PAYMENT_QUERY,
  openPaymentQueryKey,
  paymentMatchesOffer,
  PaymentConflict,
  rememberPayment,
  stageAfterSubmit,
  type Offer,
  type OfferKey,
} from "@/lib/payment-open";

const base = {
  currency: "KGS",
  days: 30,
  reviews_every_days: null,
  max_video_sec: 180,
  free_reviews: 3,
  free_max_video_sec: 90,
  max_file_mb: 200,
  free_max_file_mb: 50,
  free_coach_messages: 10,
};
const OFFERS: Record<OfferKey, Offer> = {
  creator: {
    ...base,
    key: "creator",
    plan: "starter",
    price: 599,
    reviews: 30,
    coach_messages: 50,
  },
  pro: { ...base, key: "pro", plan: "pro", price: 999, reviews: 60, coach_messages: 60 },
};

const sleep = (ms: number) => new Promise((resolve) => setTimeout(resolve, ms));

/** Сервер как в billing.open_payment: совпадающий платёж — тот же, иначе — новый с новым кодом. */
function fakeServer(offers: Record<OfferKey, Offer> = OFFERS) {
  let pending: Payment | null = null;
  let created = 0;
  const received: OfferKey[] = [];
  return {
    offers,
    received,
    get pending() {
      return pending;
    },
    async open(key: OfferKey, transitMs = 0): Promise<Payment> {
      await sleep(transitMs);
      received.push(key);
      const offer = this.offers[key];
      if (pending && paymentMatchesOffer(pending, offer)) return pending;
      created += 1;
      pending = {
        id: `00000000-0000-4000-8000-00000000000${created}`,
        payment_code: `PAY-00000${created}`,
        amount: offer.price,
        currency: offer.currency,
        days: offer.days,
        reviews: offer.reviews,
        plan: offer.plan,
        status: "pending",
        submitted: false,
        delivery: "not_sent",
        has_receipt: false,
        created_at: "2026-12-15T12:00:00Z",
        decided_at: null,
      };
      return pending;
    },
  };
}

/** Одно открытие окна: как useQuery в PaymentPanel (свой ключ, те же настройки). */
async function openWindow(
  client: QueryClient,
  server: ReturnType<typeof fakeServer>,
  key: OfferKey,
) {
  const opening = nextOpening();
  const queryKey = openPaymentQueryKey(key, opening);
  const payment = await client.fetchQuery({
    queryKey,
    queryFn: () => inOrder(() => server.open(key)),
    ...OPEN_PAYMENT_QUERY,
  });
  return { queryKey, payment };
}

describe("окно оплаты: свежий платёж при каждом открытии", () => {
  it("Creator → закрыть → Pro → закрыть → Creator: каждый раз запрос и платёж с сервера", async () => {
    const client = new QueryClient();
    const server = fakeServer();

    const first = await openWindow(client, server, "creator");
    await sleep(5); // окно закрыто: gcTime 0 — данные открытия забыты
    expect(client.getQueryData(first.queryKey)).toBeUndefined();
    const pro = await openWindow(client, server, "pro");
    await sleep(5);
    const again = await openWindow(client, server, "creator");

    expect(server.received).toEqual(["creator", "pro", "creator"]);
    // Показан ровно текущий платёж сервера, не прошлый Creator из кеша.
    expect(again.payment).toEqual(server.pending);
    expect(again.payment.payment_code).not.toBe(first.payment.payment_code);
    expect(pro.payment.amount).toBe(999);
    expect(again.payment.amount).toBe(599);
    expect(paymentMatchesOffer(again.payment, OFFERS.creator)).toBe(true);
  });

  it("повторное открытие того же тарифа спрашивает сервер снова, код сохраняется", async () => {
    const client = new QueryClient();
    const server = fakeServer();
    const first = await openWindow(client, server, "pro");
    const second = await openWindow(client, server, "pro");
    expect(server.received).toEqual(["pro", "pro"]);
    expect(second.payment.payment_code).toBe(first.payment.payment_code);
    expect(openPaymentQueryKey("pro", 1)).not.toEqual(openPaymentQueryKey("pro", 2));
  });

  it("цена тарифа изменилась: прежний платёж не совпадает и не показывается как актуальный", async () => {
    const client = new QueryClient();
    const server = fakeServer();
    const old = await openWindow(client, server, "pro");
    server.offers = { ...OFFERS, pro: { ...OFFERS.pro, price: 799 } };

    expect(paymentMatchesOffer(old.payment, server.offers.pro)).toBe(false);
    const fresh = await openWindow(client, server, "pro");
    expect(fresh.payment.amount).toBe(799);
    expect(fresh.payment.payment_code).not.toBe(old.payment.payment_code);
  });

  it("ошибка сервера: один запрос без автоповтора, «Повторить» берёт свежий платёж", async () => {
    const client = new QueryClient();
    const server = fakeServer();
    let calls = 0;
    const queryKey = openPaymentQueryKey("creator", nextOpening());
    const queryFn = () =>
      inOrder(async () => {
        calls += 1;
        if (calls === 1) throw new Error("Сервер не ответил");
        return server.open("creator");
      });
    await expect(client.fetchQuery({ queryKey, queryFn, ...OPEN_PAYMENT_QUERY })).rejects.toThrow(
      "Сервер не ответил",
    );
    expect(calls).toBe(1);
    // Ошибка не ломает очередь: следующий запрос уходит.
    const retried = await client.fetchQuery({ queryKey, queryFn, ...OPEN_PAYMENT_QUERY });
    expect(calls).toBe(2);
    expect(retried.amount).toBe(599);
  });

  it("быстрое переключение: запросы уходят по очереди, на экране — последний выбор", async () => {
    const server = fakeServer();
    // Ответ на Creator идёт долго, Pro выбран сразу после.
    const slowCreator = inOrder(() => server.open("creator", 30));
    const fastPro = inOrder(() => server.open("pro", 0));
    const [, shown] = await Promise.all([slowCreator, fastPro]);

    expect(server.received).toEqual(["creator", "pro"]);
    expect(server.pending).toEqual(shown);
    expect(shown.plan).toBe("pro");
  });

  it("без очереди поздний Creator заменил бы показанный Pro (то, от чего защищает inOrder)", async () => {
    const server = fakeServer();
    const [, shown] = await Promise.all([server.open("creator", 30), server.open("pro", 0)]);
    expect(server.received).toEqual(["pro", "creator"]);
    expect(server.pending?.plan).toBe("starter");
    expect(shown.plan).toBe("pro");
  });
});

describe("сверка платежа с тарифом", () => {
  it("сумма, валюта, срок, лимит и тариф должны совпасть целиком", async () => {
    const server = fakeServer();
    const payment = await server.open("creator");
    expect(paymentMatchesOffer(payment, OFFERS.creator)).toBe(true);
    expect(paymentMatchesOffer(payment, OFFERS.pro)).toBe(false);
    for (const change of [
      { amount: 400 },
      { currency: "USD" },
      { days: 365 },
      { reviews: 100 },
      { plan: "pro" },
    ]) {
      expect(paymentMatchesOffer({ ...payment, ...change }, OFFERS.creator)).toBe(false);
    }
    // Старые платежи Pro: 1000 сом / 30 дней и $140 / 365 дней — не новый Pro.
    const legacy = { ...payment, plan: "pro", reviews: 30 };
    expect(paymentMatchesOffer({ ...legacy, amount: 1000 }, OFFERS.pro)).toBe(false);
    expect(
      paymentMatchesOffer({ ...legacy, amount: 140, currency: "USD", days: 365 }, OFFERS.pro),
    ).toBe(false);
  });

  it("409 на «Я оплатил» различим: окно просит обновить данные", () => {
    const conflict = new PaymentConflict("Тариф или цена изменились");
    expect(conflict).toBeInstanceOf(Error);
    expect(conflict).toBeInstanceOf(PaymentConflict);
    expect(new Error("x")).not.toBeInstanceOf(PaymentConflict);
  });

  it("после отправки страница показывает ожидание, а не форму оплаты", async () => {
    const { BillingView, BILLING_QUERY_KEY } = await import("@/components/billing/billing-view");
    const server = fakeServer();
    const payment = { ...(await server.open("pro")), submitted: true };
    const client = new QueryClient();
    client.setQueryData([BILLING_QUERY_KEY], {
      offer: OFFERS.creator,
      offers: [OFFERS.creator, OFFERS.pro],
      access: { active: false, ends_at: null, reviews_left: 0, reviews_limit: 0, plan: null },
      payment,
    });
    const html = renderToStaticMarkup(
      <QueryClientProvider client={client}>
        <BillingView />
      </QueryClientProvider>,
    );
    expect(html).toContain("Платёж отправлен на проверку");
    expect(html).toContain(payment.payment_code);
    expect(html).not.toContain("Я оплатил");
  });
});

describe("какой платёж заменяет выбор (replaces, W3)", () => {
  const billing = (payment: Payment | null) => ({
    offer: OFFERS.creator,
    offers: [OFFERS.creator, OFFERS.pro],
    access: { active: false, ends_at: null, reviews_left: 0, reviews_limit: 0, plan: null },
    payment,
  });

  it("replaces — платёж, который видит вкладка; открытый становится видимым", async () => {
    const server = fakeServer();
    const client = new QueryClient();
    client.setQueryData([BILLING_QUERY_KEY], billing(null));
    const sent: (string | null)[] = [];
    const open = (key: OfferKey) =>
      inOrder(async () => {
        const replaces = knownPaymentId(client.getQueryData([BILLING_QUERY_KEY]));
        sent.push(replaces);
        const payment = await server.open(key, key === "creator" ? 20 : 0);
        rememberPayment(client, payment);
        return payment;
      });
    // Быстро Creator → Pro: второй запрос уходит после ответа на первый и знает его платёж.
    const [creator, pro] = await Promise.all([open("creator"), open("pro")]);
    expect(sent).toEqual([null, creator.id]);
    expect(knownPaymentId(client.getQueryData([BILLING_QUERY_KEY]))).toBe(pro.id);
  });

  it("без данных страницы — null; кеш страницы без загрузки не создаётся", () => {
    const client = new QueryClient();
    expect(knownPaymentId(undefined)).toBeNull();
    rememberPayment(client, {
      ...billing(null).offer,
    } as unknown as Payment);
    expect(client.getQueryData([BILLING_QUERY_KEY])).toBeUndefined();
  });

  it("после «Я оплатил»: доставлено — ожидание, неизвестно — свой экран", async () => {
    const payment = await fakeServer().open("pro");
    expect(stageAfterSubmit({ ...payment, delivery: "sent", submitted: true })).toEqual({
      kind: "waiting",
    });
    expect(stageAfterSubmit({ ...payment, delivery: "unknown" })).toEqual({ kind: "unknown" });
  });

  it("доставка неизвестна: страница сразу показывает экран с повторной отправкой", async () => {
    const { BillingView } = await import("@/components/billing/billing-view");
    const payment = { ...(await fakeServer().open("pro")), delivery: "unknown" as const };
    const client = new QueryClient();
    client.setQueryData([BILLING_QUERY_KEY], billing(payment));
    const html = renderToStaticMarkup(
      <QueryClientProvider client={client}>
        <BillingView />
      </QueryClientProvider>,
    );
    expect(html).toContain("Не уверены, что заявка дошла до администратора");
    expect(html).toContain("Отправить уведомление ещё раз");
    expect(html).toContain("Деньги повторно не переводи");
    expect(html).toContain(payment.payment_code);
    expect(html).not.toContain("Я оплатил");
  });
});
