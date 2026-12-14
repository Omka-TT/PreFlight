"use client";

import {
  CalendarDays,
  Check,
  FileVideo,
  Languages,
  LineChart,
  MessageSquareText,
  Palette,
  Share2,
  ScanSearch,
  Sparkles,
  Target,
  Upload,
  WandSparkles,
  Zap,
} from "lucide-react";
import Link from "next/link";
import type { ReactNode } from "react";

import { LandingNavbar, SIGN_UP_HREF } from "@/components/landing/navbar";
import { ReportMock } from "@/components/landing/report-mock";
import { Logo } from "@/components/logo";
import { Reveal, StaggerItem, StaggerList } from "@/components/motion";
import type { PublicPlans } from "@/lib/api-types";
import { formatMessage, getMessages } from "@/lib/i18n";
import { formatMoney, isMonthly, isYear } from "@/lib/money";
import { countRu, durationRu } from "@/lib/plural";
import { cn } from "@/lib/utils";

const messages = getMessages();
const text = messages.landing;

const ctaClass =
  "shine cta hover:shadow-glow focus-visible:ring-ring rounded-control inline-flex items-center justify-center gap-2 font-semibold transition-[transform,box-shadow] duration-200 ease-out hover:-translate-y-0.5 focus-visible:ring-2 focus-visible:outline-none active:scale-[0.97]";

/** «Проверь свой [Reels]…»: слова в квадратных скобках — градиентом. */
function Highlighted({ value }: { value: string }) {
  return value.split(/(\[[^\]]+\])/).map((part, index) =>
    part.startsWith("[") ? (
      <span key={index} className="text-gradient">
        {part.slice(1, -1)}
      </span>
    ) : (
      part
    ),
  );
}

function Section({
  id,
  eyebrow,
  title,
  children,
}: {
  id: string;
  eyebrow: string;
  title: string;
  children: ReactNode;
}) {
  return (
    <section id={id} aria-labelledby={`${id}-title`} className="scroll-mt-20 py-16 sm:py-24">
      <div className="mx-auto max-w-6xl px-4 sm:px-6">
        <Reveal className="mx-auto max-w-2xl text-center">
          <p className="text-primary text-xs font-semibold tracking-[0.18em] uppercase">
            {eyebrow}
          </p>
          <h2
            id={`${id}-title`}
            className="mt-3 text-3xl font-semibold tracking-tight text-balance sm:text-4xl"
          >
            {title}
          </h2>
        </Reveal>
        <div className="mt-10 sm:mt-14">{children}</div>
      </div>
    </section>
  );
}

function Hero({ plans }: { plans: PublicPlans | null }) {
  return (
    <section className="relative overflow-hidden pt-14 pb-16 sm:pt-20 sm:pb-24">
      <div aria-hidden="true" className="landing-glow pointer-events-none absolute inset-0" />
      <div className="relative mx-auto max-w-6xl px-4 text-center sm:px-6">
        <p className="animate-rise-in border-hairline bg-primary-soft/60 text-primary inline-flex items-center gap-2 rounded-full border px-3 py-1 text-[0.7rem] font-semibold tracking-[0.14em] uppercase sm:text-xs">
          <Sparkles className="h-3.5 w-3.5" aria-hidden="true" />
          {text.hero.badge}
        </p>
        <h1
          className="animate-rise-in mx-auto mt-6 max-w-4xl text-4xl leading-[1.1] font-semibold tracking-tight text-balance sm:text-5xl lg:text-6xl"
          style={{ animationDelay: "60ms" }}
        >
          <Highlighted value={text.hero.title} />
        </h1>
        <p
          className="animate-rise-in text-muted-foreground mx-auto mt-5 max-w-2xl text-base text-pretty sm:text-lg"
          style={{ animationDelay: "120ms" }}
        >
          {text.hero.subtitle}
        </p>
        <div
          className="animate-rise-in mt-8 flex flex-col items-center gap-3"
          style={{ animationDelay: "180ms" }}
        >
          <Link
            href={SIGN_UP_HREF}
            className={cn(ctaClass, "h-12 w-full px-7 text-base sm:w-auto")}
          >
            <Zap className="h-5 w-5" aria-hidden="true" />
            {text.hero.cta}
          </Link>
          <p className="text-muted-foreground text-sm">
            {plans
              ? formatMessage(text.hero.note, {
                  free: countRu(plans.free_reviews, text.units.reviews),
                })
              : text.hero.noteFallback}
          </p>
        </div>
        <Reveal className="mt-12 sm:mt-16">
          <ReportMock />
        </Reveal>
      </div>
    </section>
  );
}

const STEP_ICONS = [Upload, ScanSearch, WandSparkles] as const;

function HowItWorks({ plans }: { plans: PublicPlans | null }) {
  return (
    <Section id="how" eyebrow={text.how.eyebrow} title={text.how.title}>
      <StaggerList as="ol" className="grid gap-4 md:grid-cols-3">
        {text.how.steps.map((step, index) => {
          const Icon = STEP_ICONS[index] ?? FileVideo;
          const body =
            "textFallback" in step && !plans
              ? step.textFallback
              : formatMessage(step.text, {
                  paidLength: plans ? durationRu(plans.paid_max_video_sec, text.units) : "",
                });
          return (
            <StaggerItem
              key={step.title}
              className="surface surface-glow relative p-6 transition-transform duration-200 ease-out hover:-translate-y-1"
            >
              <span className="text-muted-foreground absolute top-5 right-6 text-4xl font-semibold tabular-nums opacity-30">
                {index + 1}
              </span>
              <span className="cta flex h-11 w-11 items-center justify-center rounded-xl">
                <Icon className="h-5 w-5" aria-hidden="true" />
              </span>
              <h3 className="mt-5 text-lg font-semibold">{step.title}</h3>
              <p className="text-muted-foreground mt-2 text-sm">{body}</p>
            </StaggerItem>
          );
        })}
      </StaggerList>
    </Section>
  );
}

const FEATURE_ICONS = [
  Target,
  MessageSquareText,
  Palette,
  CalendarDays,
  LineChart,
  Share2,
  Languages,
] as const;
// Новые возможности (декабрь 2026) — с пометкой «Новое».
const NEW_FEATURES = new Set([1, 2, 3, 6]);

type Feature = { title: string; text: string; demo?: string[] };

/**
 * Витрина возможностей: 7 карточек. На компьютере 3 колонки — первая (хук и темп) и
 * последняя (три языка) шире; на телефоне одна колонка.
 */
function Features() {
  const items = text.features.items as Feature[];
  return (
    <Section id="features" eyebrow={text.features.eyebrow} title={text.features.title}>
      <StaggerList className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
        {items.map((item, index) => {
          const wide = index === 0;
          return (
            <StaggerItem
              key={item.title}
              className={cn(
                "surface surface-glow group relative overflow-hidden p-6 transition-transform duration-200 ease-out hover:-translate-y-0.5",
                wide && "sm:col-span-2",
                index === items.length - 1 && "lg:col-span-2",
                index === 0 && "md:p-8",
              )}
            >
              <FeatureHead
                index={index}
                title={item.title}
                text={item.text}
                fresh={NEW_FEATURES.has(index)}
              />
              {index === 0 ? <HookBars /> : null}
              {item.demo ? <FeatureDemo index={index} values={item.demo} /> : null}
            </StaggerItem>
          );
        })}
      </StaggerList>
    </Section>
  );
}

/** Микро-анимация первой карточки: шкалы хука заполняются при наведении. */
function HookBars() {
  return (
    <div aria-hidden="true" className="mt-8 space-y-3">
      {[62, 84, 48].map((value, index) => (
        <div key={index} className="bg-muted h-2 overflow-hidden rounded-full">
          <div
            className="from-cta-from to-cta-to h-full origin-left scale-x-75 rounded-full bg-gradient-to-r transition-transform duration-500 ease-out group-hover:scale-x-100"
            style={{ width: `${value}%` }}
          />
        </div>
      ))}
    </div>
  );
}

/** Примеры внутри карточки: варианты хука у продюсера, языки — у «Трёх языков». */
function FeatureDemo({ index, values }: { index: number; values: string[] }) {
  const languages = index === FEATURE_ICONS.length - 1;
  return (
    <ul aria-hidden="true" className={cn("mt-5 flex gap-2", languages ? "flex-wrap" : "flex-col")}>
      {values.map((value, position) => (
        <li
          key={value}
          style={{ transitionDelay: `${position * 60}ms` }}
          className={cn(
            "bg-muted text-foreground rounded-lg px-3 py-2 text-xs transition-transform duration-300 ease-out group-hover:translate-x-1",
            languages && "rounded-full px-4 font-medium",
          )}
        >
          {languages ? value : `${position + 1}) ${value}`}
        </li>
      ))}
    </ul>
  );
}

function FeatureHead({
  index,
  title,
  text: body,
  fresh,
}: {
  index: number;
  title: string;
  text: string;
  fresh: boolean;
}) {
  const Icon = FEATURE_ICONS[index] ?? Sparkles;
  return (
    <>
      <div className="flex items-center justify-between gap-3">
        <span className="ai-action text-primary flex h-11 w-11 items-center justify-center rounded-xl transition-transform duration-200 ease-out group-hover:scale-110">
          <Icon className="h-5 w-5" aria-hidden="true" />
        </span>
        {fresh ? (
          <span className="cta rounded-full px-2.5 py-0.5 text-xs font-semibold">
            {text.features.new}
          </span>
        ) : null}
      </div>
      <h3 className="mt-5 text-xl font-semibold">{title}</h3>
      <p className="text-muted-foreground mt-2 max-w-md text-sm sm:text-base">{body}</p>
    </>
  );
}

function PlanCard({
  name,
  price,
  period,
  items,
  cta,
  highlighted,
  badge,
}: {
  name: string;
  price: string | null;
  period: string;
  items: string[];
  cta: string;
  highlighted?: boolean;
  badge?: string;
}) {
  return (
    <StaggerItem
      className={cn(
        "surface surface-glow relative flex flex-col p-6 sm:p-8",
        highlighted && "ring-primary/60 shadow-glow ring-1",
      )}
    >
      {badge ? (
        <span className="cta absolute -top-3 left-6 rounded-full px-3 py-1 text-xs font-semibold">
          {badge}
        </span>
      ) : null}
      <h3 className="text-lg font-semibold">{name}</h3>
      {price ? (
        <p className="mt-4 flex flex-wrap items-baseline gap-x-2 gap-y-1">
          <span className="text-4xl font-semibold tracking-tight whitespace-nowrap tabular-nums">
            {price}
          </span>
          <span className="text-muted-foreground text-sm">{period}</span>
        </p>
      ) : null}
      <ul className="mt-6 flex-1 space-y-3 text-sm">
        {items.map((item) => (
          <li key={item} className="flex gap-2.5">
            <Check className="text-primary mt-0.5 h-4 w-4 shrink-0" aria-hidden="true" />
            {item}
          </li>
        ))}
      </ul>
      <Link
        href={SIGN_UP_HREF}
        className={cn(
          highlighted
            ? cn(ctaClass, "h-11")
            : "surface rounded-control focus-visible:ring-ring flex h-11 items-center justify-center text-sm font-semibold transition-transform duration-200 ease-out hover:-translate-y-0.5 focus-visible:ring-2 focus-visible:outline-none",
          "mt-8",
        )}
      >
        {cta}
      </Link>
    </StaggerItem>
  );
}

function Pricing({ plans }: { plans: PublicPlans | null }) {
  const free = text.pricing.free;
  const pro = text.pricing.pro;
  const units = text.units;
  const freeItems = plans
    ? [
        formatMessage(free.reviews, { reviews: countRu(plans.free_reviews, units.reviews) }),
        formatMessage(free.length, { length: durationRu(plans.free_max_video_sec, units) }),
        formatMessage(free.coach, { coach: countRu(plans.free_coach_per_day, units.messages) }),
        free.report,
      ]
    : [free.report];
  const proItems = [
    ...(plans
      ? [
          formatMessage(
            isMonthly(plans.paid_reviews_every_days) ? pro.reviewsMonthly : pro.reviews,
            {
              reviews: countRu(plans.paid_reviews, units.reviews),
            },
          ),
          formatMessage(pro.length, { length: durationRu(plans.paid_max_video_sec, units) }),
          formatMessage(pro.coach, { coach: countRu(plans.paid_coach_per_day, units.messages) }),
        ]
      : []),
    pro.compare,
    pro.markers,
    pro.accuracy,
  ];
  return (
    <Section id="pricing" eyebrow={text.pricing.eyebrow} title={text.pricing.title}>
      <StaggerList className="mx-auto grid max-w-4xl gap-6 md:grid-cols-2">
        <PlanCard
          name={free.name}
          price={plans ? formatMoney(0, plans.currency) : null}
          period={free.period}
          items={freeItems}
          cta={free.cta}
        />
        <PlanCard
          name={pro.name}
          price={plans ? formatMoney(plans.price, plans.currency) : null}
          period={
            plans
              ? isYear(plans.days)
                ? pro.periodYear
                : formatMessage(pro.period, { days: plans.days })
              : ""
          }
          items={proItems}
          cta={pro.cta}
          highlighted
          badge={pro.badge}
        />
      </StaggerList>
      <p className="text-muted-foreground mx-auto mt-6 max-w-2xl text-center text-xs">
        {plans ? text.pricing.payNote : text.pricing.fallback}
      </p>
      <p className="text-muted-foreground mx-auto mt-2 max-w-2xl text-center text-xs">
        {messages.score.disclaimer}
      </p>
    </Section>
  );
}

function Footer() {
  const nav = text.nav;
  const footer = text.footer;
  const link =
    "text-muted-foreground hover:text-foreground focus-visible:ring-ring inline-flex min-h-10 items-center rounded text-sm transition-colors focus-visible:ring-2 focus-visible:outline-none";
  return (
    <footer className="border-hairline border-t">
      <div className="mx-auto grid max-w-6xl gap-10 px-4 py-12 sm:grid-cols-[2fr_1fr_1fr] sm:px-6">
        <div>
          <Logo href="/" />
          <p className="text-muted-foreground mt-3 max-w-xs text-sm">{footer.tagline}</p>
        </div>
        <nav aria-label={footer.product}>
          <p className="text-sm font-semibold">{footer.product}</p>
          <ul className="mt-2">
            <li>
              <a href="#how" className={link}>
                {nav.how}
              </a>
            </li>
            <li>
              <a href="#features" className={link}>
                {nav.features}
              </a>
            </li>
            <li>
              <a href="#pricing" className={link}>
                {nav.pricing}
              </a>
            </li>
            <li>
              <Link href="/login" className={link}>
                {nav.signIn}
              </Link>
            </li>
          </ul>
        </nav>
        <nav aria-label={footer.legal}>
          <p className="text-sm font-semibold">{footer.legal}</p>
          <ul className="mt-2">
            <li>
              <Link href="/legal/terms" className={link}>
                {footer.terms}
              </Link>
            </li>
            <li>
              <Link href="/legal/privacy" className={link}>
                {footer.privacy}
              </Link>
            </li>
          </ul>
        </nav>
      </div>
      <div className="border-hairline border-t">
        <p className="text-muted-foreground mx-auto max-w-6xl px-4 py-5 text-xs sm:px-6">
          {formatMessage(footer.copyright, { year: new Date().getFullYear() })} ·{" "}
          {messages.score.disclaimer}
        </p>
      </div>
    </footer>
  );
}

/** Публичная главная для гостей (вошедших proxy.ts отправляет в /home). */
export function Landing({ plans }: { plans: PublicPlans | null }) {
  return (
    <div className="min-h-screen overflow-x-clip">
      <LandingNavbar />
      <main id="main">
        <Hero plans={plans} />
        <HowItWorks plans={plans} />
        <Features />
        <Pricing plans={plans} />
      </main>
      <Footer />
    </div>
  );
}
