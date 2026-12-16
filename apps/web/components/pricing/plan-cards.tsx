import { Check, Clock3, Sparkles } from "lucide-react";
import type { ReactNode } from "react";

import { StaggerItem, StaggerList } from "@/components/motion";
import { formatMessage, getMessages } from "@/lib/i18n";
import { isYear, moneyParts } from "@/lib/money";
import { countRu, durationRu } from "@/lib/plural";
import { cn } from "@/lib/utils";

const messages = getMessages();

export type PlanKey = "free" | "creator" | "pro";

/** Числа тарифа — из API (config/plans.yaml); в коде только раскладка и тексты. */
export type PlanNumbers = {
  key: PlanKey;
  price: number;
  currency: string;
  // null — бесплатно «навсегда».
  days: number | null;
  reviews: number;
  // Проверки обновляются каждые столько дней (30 — «в месяц»).
  reviewsEveryDays?: number | null;
  maxVideoSec: number;
  // Размер файла, МБ (может не прийти от старого API — тогда строки нет).
  maxFileMb?: number;
  // Сообщений тренеру: Free — за календарный месяц, платные — за оплаченный период.
  // Старый API (кеш лендинга 5 минут при выкладке) поля не отдаёт — строки нет.
  coachMessages?: number;
};

/** Paid-план внутри API: starter — Creator, pro — Pro. */
export function planKeyOf(plan: string | null | undefined): PlanKey {
  if (plan === "pro") return "pro";
  if (plan === "starter") return "creator";
  return "free";
}

export function planName(key: PlanKey): string {
  return messages.plans[key].name;
}

function period(numbers: PlanNumbers): string {
  const text = messages.plans;
  if (numbers.days === null) return text.forever;
  if (isYear(numbers.days)) return text.perYear;
  return formatMessage(text.perDays, { days: numbers.days });
}

function coachLine(messagesCount: number, numbers: PlanNumbers): string {
  const text = messages.plans;
  const coach = countRu(messagesCount, messages.landing.units.messages);
  return numbers.days === null
    ? formatMessage(text.coachMonthly, { coach })
    : formatMessage(text.coachPeriod, { coach, days: numbers.days });
}

/**
 * Что тариф даёт сейчас (available) и что только планируется (soon). Только то, что работает
 * в коде: проверки и длина ролика (entitlements), тренер (agent/limits), сравнение, маркеры и
 * личная точность (require_pro), приоритет очереди (jobs.claim_next). Поддержка — «Скоро».
 */
export function planFeatures(numbers: PlanNumbers): { available: string[]; soon: string[] } {
  const text = messages.plans;
  const units = messages.landing.units;
  const reviews = countRu(numbers.reviews, units.reviews);
  const reviewsLine =
    numbers.days === null
      ? formatMessage(text.reviewsLifetime, { reviews })
      : numbers.reviewsEveryDays && numbers.reviewsEveryDays < numbers.days
        ? formatMessage(text.reviewsMonthly, { reviews })
        : formatMessage(text.reviewsPeriod, { reviews, days: numbers.days });
  const limits = [
    reviewsLine,
    formatMessage(text.length, { length: durationRu(numbers.maxVideoSec, units) }),
    ...(numbers.maxFileMb ? [formatMessage(text.fileSize, { mb: numbers.maxFileMb })] : []),
    ...(numbers.coachMessages === undefined ? [] : [coachLine(numbers.coachMessages, numbers)]),
  ];
  if (numbers.key === "free") {
    const free = text.free;
    return {
      available: [...limits, free.report, free.compareFirst, free.share, free.brand],
      soon: [],
    };
  }
  if (numbers.key === "creator") {
    const creator = text.creator;
    return {
      available: [creator.includes, ...limits, creator.compare, creator.markers, creator.accuracy],
      soon: [],
    };
  }
  const pro = text.pro;
  return { available: [pro.includes, ...limits, pro.priority], soon: [pro.support] };
}

function Price({ numbers }: { numbers: PlanNumbers }) {
  const parts = moneyParts(numbers.price, numbers.currency);
  return (
    <p className="mt-5 flex flex-wrap items-baseline gap-x-2 gap-y-1">
      <span className="text-5xl font-bold tracking-tight whitespace-nowrap tabular-nums">
        {/* Пустой префикс — без текстового узла: "" ломал гидратацию (ошибка React 418). */}
        {parts.prefix ? parts.prefix : null}
        {parts.number}
        {parts.suffix ? (
          <span className="ml-1.5 text-2xl font-semibold tracking-normal">{parts.suffix}</span>
        ) : null}
      </span>
      <span className="text-muted-foreground text-sm">{period(numbers)}</span>
    </p>
  );
}

export function PlanCard({
  numbers,
  current = false,
  action,
}: {
  numbers: PlanNumbers;
  current?: boolean;
  action: ReactNode;
}) {
  const text = messages.plans;
  const recommended = numbers.key === "creator";
  const { available, soon } = planFeatures(numbers);
  return (
    <StaggerItem
      data-plan={numbers.key}
      // Подъём при наведении — framer-motion: его inline-transform перекрыл бы CSS-сдвиг.
      // «Меньше движения» отключает его через MotionConfig reducedMotion="user".
      whileHover={{ y: -4, transition: { duration: 0.2, ease: "easeOut" } }}
      className={cn(
        "surface surface-glow relative flex flex-col p-6 sm:p-7",
        recommended && "ring-primary/60 shadow-glow ring-1 lg:-my-3 lg:py-9",
        current && !recommended && "ring-border ring-1",
      )}
    >
      {recommended ? (
        <span className="cta absolute -top-3 left-6 inline-flex items-center gap-1 rounded-full px-3 py-1 text-xs font-semibold">
          <Sparkles className="h-3.5 w-3.5" aria-hidden="true" />
          {text.recommended}
        </span>
      ) : null}
      <div className="flex items-start justify-between gap-3">
        <div>
          <h3 className="text-xl font-semibold">{text[numbers.key].name}</h3>
          <p className="text-muted-foreground mt-1 text-sm">{text[numbers.key].tagline}</p>
        </div>
        {current ? (
          <span className="bg-primary-soft text-primary shrink-0 rounded-full px-2.5 py-1 text-xs font-semibold">
            {text.current}
          </span>
        ) : null}
      </div>
      <Price numbers={numbers} />
      <ul className="mt-6 flex-1 space-y-2.5 text-sm">
        {available.map((item) => (
          <li key={item} className="flex gap-2.5">
            <span className="bg-primary-soft text-primary mt-0.5 flex h-4.5 w-4.5 shrink-0 items-center justify-center rounded-full">
              <Check className="h-3 w-3" aria-hidden="true" />
            </span>
            {item}
          </li>
        ))}
      </ul>
      {soon.length > 0 ? (
        <div className="border-border/60 mt-4 border-t pt-4">
          <p className="text-muted-foreground text-xs font-semibold tracking-wide uppercase">
            {text.soon}
          </p>
          <ul className="mt-2 space-y-2 text-sm">
            {soon.map((item) => (
              <li key={item} className="text-muted-foreground flex gap-2.5">
                <Clock3 className="mt-0.5 h-4 w-4 shrink-0" aria-hidden="true" />
                {item}
              </li>
            ))}
          </ul>
        </div>
      ) : null}
      <div className="mt-7">{action}</div>
    </StaggerItem>
  );
}

/** Три карточки: Free, Creator (рекомендуемый), Pro. До 1024 px — столбиком. */
export function PlanCards({
  plans,
  currentKey,
  action,
}: {
  plans: PlanNumbers[];
  currentKey?: PlanKey;
  action: (numbers: PlanNumbers) => ReactNode;
}) {
  return (
    <StaggerList className="mx-auto grid max-w-md items-stretch gap-6 pt-3 lg:max-w-5xl lg:grid-cols-3">
      {plans.map((numbers) => (
        <PlanCard
          key={numbers.key}
          numbers={numbers}
          current={currentKey === numbers.key}
          action={action(numbers)}
        />
      ))}
    </StaggerList>
  );
}
