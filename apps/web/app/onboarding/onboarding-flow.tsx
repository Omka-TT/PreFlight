"use client";

import { useQuery } from "@tanstack/react-query";
import { Check, LoaderCircle } from "lucide-react";
import { useRouter } from "next/navigation";
import { useState } from "react";

import { StaggerGroup, StaggerGroupItem } from "@/components/motion";
import { TermsText } from "@/components/terms-text";
import { DISPLAY_NAME_MAX } from "@/components/settings/display-name";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { completeOnboarding, getMe } from "@/lib/api-client";
import type { OnboardingRequest } from "@/lib/api-types";
import { formatMessage, getMessages } from "@/lib/i18n";
import { GOALS, NICHES, ONBOARDED_FLAG, PLATFORMS } from "@/lib/onboarding";
import { createClient } from "@/lib/supabase/client";
import { getBrowserAccessToken } from "@/lib/supabase/token";
import { cn } from "@/lib/utils";

const messages = getMessages();
const text = messages.onboarding;

type Platform = (typeof PLATFORMS)[number];
type Niche = (typeof NICHES)[number];
type Goal = (typeof GOALS)[number];

const STEPS = 4;

/**
 * Платформа (можно несколько), ниша, цель и имя (по желанию). Согласие — на первом шаге,
 * если его ещё нет.
 */
export function OnboardingFlow() {
  const router = useRouter();
  const [step, setStep] = useState(0);
  const [platforms, setPlatforms] = useState<Platform[]>([]);
  const [niche, setNiche] = useState<Niche | null>(null);
  const [goal, setGoal] = useState<Goal | null>(null);
  const [name, setName] = useState("");
  const [terms, setTerms] = useState(false);
  const [pending, setPending] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const me = useQuery({
    queryKey: ["me", "onboarding"],
    queryFn: async () => {
      const token = await getBrowserAccessToken();
      if (!token) throw new Error(messages.home.errors.sessionExpired);
      const result = await getMe(token);
      if (!result.ok) throw new Error(result.message);
      return result.data;
    },
  });
  // Согласие при регистрации по почте уже есть; после входа через Google — спрашиваем здесь.
  const needsTerms = me.data ? !me.data.terms_accepted : true;

  const canNext =
    step === 0
      ? platforms.length > 0 && (!needsTerms || terms)
      : step === 1
        ? niche !== null
        : step === 2
          ? goal !== null
          : true;

  async function finish() {
    if (!niche || !goal) return;
    setPending(true);
    setError(null);
    const token = await getBrowserAccessToken();
    if (!token) {
      setPending(false);
      setError(messages.home.errors.sessionExpired);
      return;
    }
    const body: OnboardingRequest = {
      accept_terms: true,
      data_improvement_consent: false,
      platforms,
      niche,
      goal,
      display_name: name.trim() || null,
    };
    const result = await completeOnboarding(token, body);
    if (!result.ok) {
      setPending(false);
      setError(result.message);
      return;
    }
    // Отметка в токене: закрытая часть больше не ведёт сюда (источник истины — профиль).
    const supabase = createClient();
    await supabase.auth.updateUser({ data: { [ONBOARDED_FLAG]: true } });
    await supabase.auth.refreshSession();
    router.replace("/home");
    router.refresh();
  }

  return (
    <section className="surface animate-rise-in w-full max-w-md p-8">
      <p className="text-muted-foreground text-xs font-medium">
        {formatMessage(text.step, { step: step + 1, total: STEPS })}
      </p>
      <div className="mt-2 flex gap-1.5" aria-hidden="true">
        {Array.from({ length: STEPS }, (_, index) => (
          <span
            key={index}
            className={cn(
              "h-1 flex-1 rounded-full transition-colors duration-200",
              index <= step ? "bg-primary" : "bg-muted",
            )}
          />
        ))}
      </div>

      {step === 0 ? (
        <Step key={text.platformTitle} title={text.platformTitle} hint={text.platformHint} multiple>
          {PLATFORMS.map((item) => (
            <Choice
              key={item}
              label={text.platforms[item]}
              selected={platforms.includes(item)}
              multiple
              onClick={() =>
                setPlatforms((current) =>
                  current.includes(item)
                    ? current.filter((value) => value !== item)
                    : [...current, item],
                )
              }
            />
          ))}
        </Step>
      ) : step === 1 ? (
        <Step key={text.nicheTitle} title={text.nicheTitle}>
          {NICHES.map((item) => (
            <Choice
              key={item}
              label={text.niches[item]}
              selected={niche === item}
              onClick={() => setNiche(item)}
            />
          ))}
        </Step>
      ) : step === 3 ? (
        <fieldset key={text.nameTitle} className="animate-rise-in mt-6">
          <legend className="text-lg font-semibold">{text.nameTitle}</legend>
          <p className="text-muted-foreground mt-1 text-sm">{text.nameHint}</p>
          <label htmlFor="onboarding-name" className="sr-only">
            {text.nameLabel}
          </label>
          <Input
            id="onboarding-name"
            value={name}
            maxLength={DISPLAY_NAME_MAX}
            autoComplete="given-name"
            autoFocus
            placeholder={text.namePlaceholder}
            onChange={(event) => setName(event.target.value)}
            onKeyDown={(event) => {
              if (event.key === "Enter" && !pending) void finish();
            }}
            className="mt-4"
          />
        </fieldset>
      ) : (
        <Step key={text.goalTitle} title={text.goalTitle}>
          {GOALS.map((item) => (
            <Choice
              key={item}
              label={text.goals[item]}
              selected={goal === item}
              onClick={() => setGoal(item)}
            />
          ))}
        </Step>
      )}

      {step === 0 && needsTerms ? (
        <label className="mt-6 flex cursor-pointer items-start gap-2 text-sm">
          <input
            type="checkbox"
            checked={terms}
            onChange={(event) => setTerms(event.target.checked)}
            className="accent-primary mt-0.5 h-4 w-4 shrink-0 cursor-pointer"
          />
          <TermsText />
        </label>
      ) : null}

      {error ? (
        <p role="alert" className="text-danger mt-4 text-sm">
          {error}
        </p>
      ) : null}

      <div className="mt-6 flex items-center justify-between gap-3">
        {step > 0 ? (
          <Button variant="ghost" disabled={pending} onClick={() => setStep(step - 1)}>
            {text.back}
          </Button>
        ) : (
          <span />
        )}
        <Button
          disabled={!canNext || pending}
          onClick={() => (step < STEPS - 1 ? setStep(step + 1) : void finish())}
        >
          {pending ? <LoaderCircle className="h-4 w-4 animate-spin" aria-hidden="true" /> : null}
          {step < STEPS - 1 ? text.next : text.finish}
        </Button>
      </div>
    </section>
  );
}

function Step({
  title,
  hint,
  multiple = false,
  children,
}: {
  title: string;
  hint?: string;
  multiple?: boolean;
  children: React.ReactNode;
}) {
  return (
    <fieldset className="animate-rise-in mt-6">
      <legend className="text-lg font-semibold">{title}</legend>
      {hint ? <p className="text-muted-foreground mt-1 text-sm">{hint}</p> : null}
      <StaggerGroup role={multiple ? "group" : "radiogroup"} className="mt-4 flex flex-wrap gap-2">
        {children}
      </StaggerGroup>
    </fieldset>
  );
}

function Choice({
  label,
  selected,
  multiple = false,
  onClick,
}: {
  label: string;
  selected: boolean;
  multiple?: boolean;
  onClick: () => void;
}) {
  return (
    <StaggerGroupItem>
      <button
        type="button"
        role={multiple ? "checkbox" : "radio"}
        aria-checked={selected}
        onClick={onClick}
        className={cn(
          "focus-visible:ring-ring inline-flex min-h-10 cursor-pointer items-center gap-1.5 rounded-full px-4 text-sm font-medium transition-[transform,background-color,color] duration-150 active:scale-[0.97] focus-visible:ring-2 focus-visible:outline-none",
          selected
            ? "bg-primary text-primary-foreground"
            : "bg-muted text-foreground hover:bg-primary-soft",
        )}
      >
        {selected ? <Check className="h-4 w-4" aria-hidden="true" /> : null}
        {label}
      </button>
    </StaggerGroupItem>
  );
}
