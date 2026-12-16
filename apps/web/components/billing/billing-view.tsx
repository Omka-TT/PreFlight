"use client";

import { dateFormat } from "@/lib/format";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  Check,
  CircleAlert,
  CircleCheck,
  Copy,
  ImagePlus,
  LoaderCircle,
  QrCode,
  X,
} from "lucide-react";
import { useEffect, useRef, useState, type ChangeEvent } from "react";

import {
  PlanCards,
  planKeyOf,
  planName,
  type PlanKey,
  type PlanNumbers,
} from "@/components/pricing/plan-cards";
import { Button } from "@/components/ui/button";
import { ErrorRetry } from "@/components/ui/error-retry";
import { Skeleton } from "@/components/ui/skeleton";
import {
  getBilling,
  getPayment,
  openPayment,
  requestReceiptUpload,
  submitPayment,
} from "@/lib/api-client";
import type { Billing, Payment } from "@/lib/api-types";
import { formatMessage, getMessages } from "@/lib/i18n";
import { formatMoney, isMonthly } from "@/lib/money";
import { getBrowserAccessToken } from "@/lib/supabase/token";
import { uploadFileToSignedUrl } from "@/lib/upload";
import { copyText } from "@/lib/clipboard";
import { cn } from "@/lib/utils";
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

const messages = getMessages();
const text = messages.billing;
const plans = messages.plans;

export { BILLING_QUERY_KEY };
// Свой QR владельца лежит в public/images/qr-payment.png вне Git.
const QR_FALLBACK = "/images/qr-payment.example.png";
const RECEIPT_TYPES = ["image/jpeg", "image/png", "image/webp"];
const RECEIPT_MAX_BYTES = 5 * 1024 * 1024;
// Статус платежа опрашивается, пока админ не нажал «Подтвердить» или «Отклонить».
const STATUS_POLL_MS = 4_000;

const dateFormatter = dateFormat({ dateStyle: "long" });

async function token(): Promise<string> {
  const value = await getBrowserAccessToken();
  if (!value) throw new Error(messages.home.errors.sessionExpired);
  return value;
}

const RANK: Record<PlanKey, number> = { free: 0, creator: 1, pro: 2 };

function offerNumbers(offer: Offer): PlanNumbers {
  return {
    key: offer.key,
    price: offer.price,
    currency: offer.currency,
    days: offer.days,
    reviews: offer.reviews,
    reviewsEveryDays: offer.reviews_every_days,
    maxVideoSec: offer.max_video_sec,
    maxFileMb: offer.max_file_mb,
    coachMessages: offer.coach_messages,
  };
}

function freeNumbers(offer: Offer): PlanNumbers {
  return {
    key: "free",
    price: 0,
    currency: offer.currency,
    days: null,
    reviews: offer.free_reviews,
    maxVideoSec: offer.free_max_video_sec,
    maxFileMb: offer.free_max_file_mb,
    coachMessages: offer.free_coach_messages,
  };
}

/** Страница «Тариф»: текущий доступ, три тарифа и оплата по QR с проверкой админом. */
export function BillingView() {
  const billing = useQuery({
    queryKey: [BILLING_QUERY_KEY],
    queryFn: async (): Promise<Billing> => {
      const result = await getBilling(await token());
      if (!result.ok) throw new Error(result.message);
      return result.data;
    },
  });
  const [chosen, setChosen] = useState<OfferKey | null>(null);

  if (billing.isPending) {
    return (
      <div className="space-y-4" role="status" aria-label={messages.common.loading}>
        <Skeleton className="rounded-card h-28" />
        <Skeleton className="rounded-card h-72" />
      </div>
    );
  }
  // Ошибка только первой загрузки: если данные уже есть (повторный запрос после смены языка
  // или фокуса упал), блок оплаты остаётся на экране и выбранный чек не теряется.
  if (!billing.data) {
    return (
      <p role="alert" className="text-danger text-sm">
        {billing.error?.message ?? messages.common.loading}
      </p>
    );
  }
  const { access, payment } = billing.data;
  const offers = billing.data.offers ?? [];
  const currentKey: PlanKey = access.active ? planKeyOf(access.plan) : "free";
  const pendingKey = payment ? planKeyOf(payment.plan) : null;
  // Отправленный админу платёж (или с неизвестной доставкой) — сразу его экран; черновик —
  // по выбору тарифа.
  const locked = payment !== null && (payment.submitted || payment.delivery === "unknown");
  const panelKey: OfferKey | null = locked ? (pendingKey === "pro" ? "pro" : "creator") : chosen;
  const panelOffer = offers.find((offer) => offer.key === panelKey) ?? null;
  const firstOffer = offers[0];

  function actionFor(numbers: PlanNumbers) {
    if (numbers.key === "free") {
      return currentKey === "free" ? (
        <p className="text-muted-foreground flex h-11 items-center justify-center text-sm">
          {plans.current}
        </p>
      ) : null;
    }
    const key: OfferKey = numbers.key;
    const name = planName(key);
    const label =
      pendingKey === key
        ? plans.continuePay
        : currentKey === key
          ? formatMessage(plans.extend, { plan: name })
          : RANK[key] > RANK[currentKey] && currentKey !== "free"
            ? formatMessage(plans.upgrade, { plan: name })
            : formatMessage(plans.pay, { plan: name });
    return (
      <Button
        variant={key === "creator" ? "primary" : "secondary"}
        className="h-11 w-full text-base"
        onClick={() => setChosen(key)}
      >
        {label}
      </Button>
    );
  }

  return (
    <div className="space-y-8">
      <section className="surface animate-rise-in p-5 md:p-6">
        <p className="text-muted-foreground text-sm">{text.current}</p>
        {access.active ? (
          <p className="mt-1 text-lg font-semibold text-balance">
            {formatMessage(plans.paidActive, { plan: planName(currentKey) })}
            {" · "}
            {formatMessage(text.activeUntil, {
              date: access.ends_at ? dateFormatter.format(new Date(access.ends_at)) : "—",
            })}
            {/* На телефоне — своей строкой: иначе «г.» из даты слипалось с остатком. */}
            <span className="text-muted-foreground block text-sm font-normal sm:ml-2 sm:inline">
              {formatMessage(text.reviewsLeft, {
                left: access.reviews_left,
                limit: access.reviews_limit,
              })}
            </span>
          </p>
        ) : firstOffer ? (
          <p className="mt-1 text-lg font-semibold">
            {formatMessage(text.free, {
              reviews: firstOffer.free_reviews,
              seconds: firstOffer.free_max_video_sec,
            })}
          </p>
        ) : null}
      </section>

      {panelOffer ? (
        <PaymentPanel
          key={panelOffer.key}
          initial={locked ? payment : null}
          offer={panelOffer}
          onClose={() => setChosen(null)}
        />
      ) : firstOffer ? (
        <section aria-labelledby="plans-title">
          <h2 id="plans-title" className="sr-only">
            {text.plansTitle}
          </h2>
          <PlanCards
            plans={[freeNumbers(firstOffer), ...offers.map(offerNumbers)]}
            currentKey={currentKey}
            action={actionFor}
          />
          <p className="text-muted-foreground mx-auto mt-6 max-w-2xl text-center text-xs">
            {plans.noRenewal}
          </p>
        </section>
      ) : null}
    </div>
  );
}

type Stage =
  | { kind: "form" }
  | { kind: "sending"; progress: number | null }
  | { kind: "waiting" }
  | { kind: "unknown" }
  | { kind: "approved" }
  | { kind: "rejected" };

type ReceiptError = { key: "receiptType" | "receiptSize" | "generic" } | { message: string };

function PaymentPanel({
  initial,
  offer,
  onClose,
}: {
  initial: Payment | null;
  offer: Offer;
  onClose: () => void;
}) {
  const queryClient = useQueryClient();
  // Каждое открытие окна — свой запрос к серверу: сумма и код прошлого открытия (другого
  // тарифа или до смены цены) не показываются как актуальные.
  const [opening] = useState(nextOpening);
  const opened = useQuery({
    queryKey: openPaymentQueryKey(offer.key, opening),
    enabled: initial === null,
    queryFn: () =>
      inOrder(async (): Promise<Payment> => {
        // Какой платёж клиент видит сейчас: сервер заменит только его (W3). Читается в
        // момент отправки, после ответов на прошлые выборы из этой вкладки.
        const replaces = knownPaymentId(queryClient.getQueryData<Billing>([BILLING_QUERY_KEY]));
        const result = await openPayment(await token(), offer.key, replaces);
        if (!result.ok) {
          if (result.status === 409) throw new PaymentConflict(result.message);
          throw new Error(result.message);
        }
        rememberPayment(queryClient, result.data);
        return result.data;
      }),
    ...OPEN_PAYMENT_QUERY,
    // Открытие платежа — запись на сервере: при смене языка не перезапрашивается.
    meta: { keepOnLocaleChange: true },
  });
  const payment = initial ?? opened.data ?? null;
  // Платёж не совпал с выбранным предложением (цена изменилась между загрузками):
  // QR и «Я оплатил» не показываются, пока данные не обновлены.
  const stale = initial === null && payment !== null && !paymentMatchesOffer(payment, offer);
  // Сервер ответил 409 на «Я оплатил»: платёж заменён или уже отправляется.
  const [conflict, setConflict] = useState<string | null>(null);

  // Платёж изменили в другом окне, на другом устройстве или он уже у админа: страница
  // показывает текущий платёж сервера, тариф выбирается заново. Оплату не открываем вслепую:
  // иначе повтор заменил бы платёж, которого пользователь не видел (W3).
  async function refreshAndClose() {
    setConflict(null);
    await queryClient.refetchQueries({ queryKey: [BILLING_QUERY_KEY] });
    onClose();
  }

  // Повтор открытия (ошибка сети, цена изменилась): replaces — платёж, открытый этой
  // вкладкой (rememberPayment); если на сервере уже другой — 409 и refreshAndClose.
  function reload() {
    setConflict(null);
    setError(null);
    void queryClient.invalidateQueries({ queryKey: [BILLING_QUERY_KEY] });
    if (initial === null) void opened.refetch();
  }
  const [stage, setStage] = useState<Stage>(
    initial?.submitted
      ? { kind: "waiting" }
      : initial?.delivery === "unknown"
        ? { kind: "unknown" }
        : { kind: "form" },
  );
  const [file, setFile] = useState<File | null>(null);
  const [preview, setPreview] = useState<string | null>(null);
  // Ошибка — ключом словаря или текстом сервера: ключ переводится и после смены языка.
  const [receiptError, setError] = useState<ReceiptError | null>(null);
  const error =
    receiptError === null
      ? null
      : "key" in receiptError
        ? text.errors[receiptError.key]
        : receiptError.message;
  const [copied, setCopied] = useState(false);
  const [copyFailed, setCopyFailed] = useState(false);
  const inputRef = useRef<HTMLInputElement>(null);

  // Ждём решения админа: опрос статуса раз в 4 с.
  const status = useQuery({
    queryKey: ["payment", payment?.id ?? "none"],
    enabled: (stage.kind === "waiting" || stage.kind === "unknown") && payment !== null,
    refetchInterval: STATUS_POLL_MS,
    queryFn: async (): Promise<Payment> => {
      const result = await getPayment(await token(), payment?.id ?? "");
      if (!result.ok) throw new Error(result.message);
      return result.data;
    },
  });
  const decided = status.data?.status;
  useEffect(() => {
    if (decided === "approved" || decided === "rejected") {
      void queryClient.invalidateQueries({ queryKey: [BILLING_QUERY_KEY] });
      void queryClient.invalidateQueries({ queryKey: ["me"] });
    }
  }, [decided, queryClient]);
  const shown: Stage =
    decided === "approved"
      ? { kind: "approved" }
      : decided === "rejected"
        ? { kind: "rejected" }
        : stage.kind === "unknown" && status.data?.submitted
          ? { kind: "waiting" }
          : stage;

  // Ссылка на превью освобождается при замене чека и при уходе со страницы.
  useEffect(
    () => () => {
      if (preview) URL.revokeObjectURL(preview);
    },
    [preview],
  );

  function pick(event: ChangeEvent<HTMLInputElement>) {
    const chosen = event.target.files?.[0] ?? null;
    event.target.value = "";
    setError(null);
    if (!chosen) return;
    if (!RECEIPT_TYPES.includes(chosen.type)) {
      setError({ key: "receiptType" });
      return;
    }
    if (chosen.size > RECEIPT_MAX_BYTES) {
      setError({ key: "receiptSize" });
      return;
    }
    setFile(chosen);
    setPreview(URL.createObjectURL(chosen));
  }

  const send = useMutation({
    mutationFn: async () => {
      if (!payment) return;
      const access = await token();
      if (file) {
        setStage({ kind: "sending", progress: 0 });
        const signed = await requestReceiptUpload(access, payment.id, file.type, file.size);
        if (!signed.ok) throw new Error(signed.message);
        await uploadFileToSignedUrl(signed.data.upload_url, file, {
          onProgress: (progress) => setStage({ kind: "sending", progress }),
        });
      }
      setStage({ kind: "sending", progress: null });
      const result = await submitPayment(access, payment.id);
      if (!result.ok) {
        if (result.status === 409) throw new PaymentConflict(result.message);
        throw new Error(result.message);
      }
      return result.data;
    },
    onSuccess: (result) => {
      if (result) setStage(stageAfterSubmit(result));
      void queryClient.invalidateQueries({ queryKey: [BILLING_QUERY_KEY] });
    },
    onError: (failure) => {
      setStage({ kind: "form" });
      if (failure instanceof PaymentConflict) {
        setConflict(failure.message);
        void queryClient.invalidateQueries({ queryKey: [BILLING_QUERY_KEY] });
        return;
      }
      setError(failure instanceof Error ? { message: failure.message } : { key: "generic" });
    },
  });

  // Доставка неизвестна: уведомление админу ещё раз — только по нажатию пользователя.
  const [resendError, setResendError] = useState<string | null>(null);
  const resend = useMutation({
    mutationFn: async (): Promise<Payment | null> => {
      if (!payment) return null;
      const result = await submitPayment(await token(), payment.id, { resend: true });
      if (!result.ok) throw new Error(result.message);
      return result.data;
    },
    onSuccess: (result) => {
      if (result === null) return;
      const next = stageAfterSubmit(result);
      setStage(next);
      if (next.kind === "unknown") setResendError(text.resendUncertain);
      void queryClient.invalidateQueries({ queryKey: [BILLING_QUERY_KEY] });
    },
    onError: (failure) => {
      setResendError(failure instanceof Error ? failure.message : text.errors.generic);
    },
  });

  async function copyCode() {
    if (!payment) return;
    const ok = await copyText(payment.payment_code);
    setCopyFailed(!ok);
    setCopied(ok);
    if (ok) window.setTimeout(() => setCopied(false), 1500);
  }

  if (opened.isError && !opened.isFetching) {
    // 409 при выборе: платёж изменили в другом окне, на другом устройстве или он уже у админа.
    // Повтор не открывает оплату вслепую: страница показывает текущий платёж, выбор — заново.
    const retry = opened.error instanceof PaymentConflict ? refreshAndClose : reload;
    return (
      <ErrorRetry
        message={opened.error.message}
        onRetry={() => void retry()}
        className="surface p-5"
      />
    );
  }
  if (conflict !== null) {
    return (
      <ErrorRetry
        message={conflict}
        onRetry={() => void refreshAndClose()}
        className="surface p-5"
      />
    );
  }
  if (stale && !opened.isFetching) {
    return (
      <ErrorRetry
        message={text.errors.stale}
        onRetry={reload}
        retrying={opened.isFetching}
        className="surface p-5"
      />
    );
  }
  if (!payment || (stale && opened.isFetching)) {
    return <Skeleton className="rounded-card h-96" />;
  }

  if (shown.kind === "approved") {
    return (
      <section className="surface animate-rise-in flex flex-col items-center p-8 text-center">
        <div className="bg-success/15 text-success flex h-16 w-16 items-center justify-center rounded-full shadow-[0_0_40px_-8px_var(--success)]">
          <CircleCheck className="h-8 w-8" aria-hidden="true" />
        </div>
        <h2 className="mt-4 text-xl font-semibold">{text.approved}</h2>
        <p className="text-muted-foreground mt-1 text-sm">
          {formatMessage(
            // Срок дольше месяца выдаётся помесячными отрезками (billing.offer.reviews_every_days).
            payment.days > 30 ? text.approvedHintMonthly : text.approvedHint,
            { days: payment.days, reviews: payment.reviews },
          )}
        </p>
      </section>
    );
  }
  if (shown.kind === "rejected") {
    return (
      <section className="surface animate-rise-in flex flex-col items-center p-8 text-center">
        <div className="bg-danger/15 text-danger flex h-16 w-16 items-center justify-center rounded-full">
          <CircleAlert className="h-8 w-8" aria-hidden="true" />
        </div>
        <h2 className="mt-4 text-xl font-semibold">{text.rejected}</h2>
        <p className="text-muted-foreground mt-1 max-w-md text-sm">{text.rejectedHint}</p>
        <Button
          className="mt-5"
          onClick={() => {
            void queryClient.invalidateQueries({ queryKey: [BILLING_QUERY_KEY] });
            onClose();
          }}
        >
          {text.tryAgain}
        </Button>
      </section>
    );
  }
  if (shown.kind === "unknown") {
    return (
      <section
        className="surface animate-rise-in flex flex-col items-center p-8 text-center"
        aria-live="polite"
      >
        <div className="bg-warning/15 text-warning flex h-16 w-16 items-center justify-center rounded-full">
          <CircleAlert className="h-8 w-8" aria-hidden="true" />
        </div>
        <h2 className="mt-4 text-xl font-semibold">{text.unknownTitle}</h2>
        <p className="text-muted-foreground mt-1 max-w-md text-sm">{text.unknownHint}</p>
        <p className="text-muted-foreground mt-4 text-xs">
          {formatMessage(text.codeLine, { code: payment.payment_code })}
        </p>
        {resendError ? (
          <p role="alert" className="text-danger mt-3 text-sm">
            {resendError}
          </p>
        ) : null}
        <Button
          className="mt-5"
          loading={resend.isPending}
          onClick={() => {
            setResendError(null);
            resend.mutate();
          }}
        >
          {text.resend}
        </Button>
      </section>
    );
  }
  if (shown.kind === "waiting") {
    return (
      <section
        className="surface animate-rise-in flex flex-col items-center p-8 text-center"
        aria-live="polite"
      >
        <div className="cta flex h-16 w-16 items-center justify-center rounded-full shadow-[0_0_0_8px_var(--primary-soft),0_12px_32px_-8px_var(--glow-ai)]">
          <LoaderCircle className="h-7 w-7 animate-spin" aria-hidden="true" />
        </div>
        <h2 className="mt-4 text-xl font-semibold">{text.waiting}</h2>
        <p className="text-muted-foreground mt-1 text-sm">{text.waitingHint}</p>
        <p className="text-muted-foreground mt-4 text-xs">
          {formatMessage(text.codeLine, { code: payment.payment_code })}
        </p>
      </section>
    );
  }

  const sending = shown.kind === "sending";
  return (
    <section className="surface animate-rise-in p-5 md:p-8">
      <div className="flex items-start justify-between gap-3">
        <div>
          <h2 className="text-xl font-semibold">{text.payTitle}</h2>
          <p className="text-muted-foreground mt-1 text-sm">
            {formatMessage(text.payFor, { plan: planName(offer.key) })}
          </p>
        </div>
        {initial === null ? (
          <Button variant="ghost" size="icon" aria-label={messages.common.cancel} onClick={onClose}>
            <X className="h-5 w-5" aria-hidden="true" />
          </Button>
        ) : null}
      </div>
      <div className="mt-5 grid gap-6 md:grid-cols-[240px_1fr]">
        <div>
          <div className="bg-card rounded-card shadow-raised overflow-hidden p-3">
            {/* Статический QR банка: public/images/qr-payment.png (вне Git). */}
            {/* eslint-disable-next-line @next/next/no-img-element */}
            <img
              src="/images/qr-payment.png"
              // Своего QR нет (новый сервер, файл вне Git) — заглушка.
              onError={(event) => {
                const image = event.currentTarget;
                if (!image.src.endsWith(QR_FALLBACK)) image.src = QR_FALLBACK;
              }}
              alt={text.qrAlt}
              width={240}
              height={240}
              className="bg-qr aspect-square w-full rounded-lg object-contain"
            />
          </div>
          <p className="text-muted-foreground mt-2 flex items-center justify-center gap-1.5 text-xs">
            <QrCode className="h-3.5 w-3.5" aria-hidden="true" />
            {text.qrHint}
          </p>
        </div>
        <div className="space-y-5">
          <div>
            <p className="text-muted-foreground text-sm">{text.amount}</p>
            <p className="text-3xl font-bold tracking-tight">
              {formatMoney(payment.amount, payment.currency)}
            </p>
          </div>
          <div>
            <p className="text-muted-foreground text-sm">{text.code}</p>
            <div className="mt-1 flex items-center gap-2">
              <code className="bg-muted rounded-control px-3 py-2 font-mono text-lg font-semibold tracking-wider select-all">
                {payment.payment_code}
              </code>
              <Button variant="secondary" size="sm" onClick={() => void copyCode()}>
                {copied ? (
                  <Check className="h-4 w-4" aria-hidden="true" />
                ) : (
                  <Copy className="h-4 w-4" aria-hidden="true" />
                )}
                {copied ? text.copied : text.copy}
              </Button>
            </div>
            {copyFailed ? (
              <p role="alert" className="text-warning mt-2 text-xs">
                {messages.common.copyFailed}
              </p>
            ) : null}
            <p className="text-muted-foreground mt-2 text-xs">{text.codeHint}</p>
          </div>
          <div>
            <p className="text-muted-foreground text-sm">{text.receipt}</p>
            <input
              ref={inputRef}
              type="file"
              accept={RECEIPT_TYPES.join(",")}
              className="sr-only"
              tabIndex={-1}
              onChange={pick}
            />
            {preview ? (
              <div className="mt-2 flex items-center gap-3">
                {/* eslint-disable-next-line @next/next/no-img-element */}
                <img
                  src={preview}
                  alt={text.receiptPreview}
                  className="rounded-control shadow-card h-24 w-24 object-cover"
                />
                <Button
                  variant="ghost"
                  size="sm"
                  disabled={sending}
                  onClick={() => {
                    setFile(null);
                    setPreview(null);
                  }}
                >
                  {text.receiptRemove}
                </Button>
              </div>
            ) : (
              <button
                type="button"
                onClick={() => inputRef.current?.click()}
                className="rounded-control border-border hover:border-primary/50 hover:bg-primary-soft/40 focus-visible:ring-ring mt-2 flex w-full cursor-pointer items-center justify-center gap-2 border-2 border-dashed px-4 py-5 text-sm transition-colors duration-200 focus-visible:ring-2 focus-visible:outline-none"
              >
                <ImagePlus className="text-primary h-5 w-5" aria-hidden="true" />
                {text.receiptPick}
              </button>
            )}
          </div>
          {error ? (
            <p role="alert" className="text-danger text-sm">
              {error}
            </p>
          ) : null}
          <Button
            className={cn("h-12 w-full text-base sm:w-auto sm:px-10")}
            disabled={sending}
            onClick={() => {
              setError(null);
              send.mutate();
            }}
          >
            {sending ? <LoaderCircle className="h-5 w-5 animate-spin" aria-hidden="true" /> : null}
            {sending && shown.progress !== null
              ? formatMessage(text.uploading, { percent: shown.progress })
              : text.paid}
          </Button>
          <p className="text-muted-foreground text-xs">
            {formatMessage(
              isMonthly(offer.reviews_every_days) ? text.whatYouGetMonthly : text.whatYouGet,
              {
                days: offer.days,
                reviews: offer.reviews,
              },
            )}
          </p>
        </div>
      </div>
    </section>
  );
}
