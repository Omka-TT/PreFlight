"use client";

import { useQuery, useQueryClient } from "@tanstack/react-query";
import { LoaderCircle } from "lucide-react";
import { useState, type FormEvent, type ReactNode } from "react";

import { useUserId } from "@/components/shell/user-context";
import { Button } from "@/components/ui/button";
import { ChoiceChip } from "@/components/ui/choice-chip";
import { Input } from "@/components/ui/input";
import { Skeleton } from "@/components/ui/skeleton";
import { getBrand, updateBrand } from "@/lib/api-client";
import type { BrandProfileInput } from "@/lib/api-types";
import { formatMessage, getMessages } from "@/lib/i18n";
import { getBrowserAccessToken } from "@/lib/supabase/token";
import { cn } from "@/lib/utils";

type Niche = NonNullable<BrandProfileInput["niche"]>;
type Tone = NonNullable<BrandProfileInput["tone"]>;
type Goal = NonNullable<BrandProfileInput["goal"]>;
type BrandPlatform = NonNullable<BrandProfileInput["platforms"]>[number];

const NICHES: readonly Niche[] = [
  "education",
  "lifestyle",
  "business",
  "humor",
  "expert",
  "games",
  "beauty",
  "travel",
  "food",
  "sport",
  "other",
];
const TONES: readonly Tone[] = [
  "friendly",
  "provocative",
  "calm_expert",
  "energetic",
  "humorous",
  "other",
];
const GOALS: readonly Goal[] = ["followers", "sales", "reach", "other"];
const PLATFORMS: readonly BrandPlatform[] = ["tiktok", "instagram_reels", "youtube_shorts"];
export const BRAND_QUERY_KEY = "brand";
const LIMITS = { niche_details: 200, audience: 400, tone_details: 200 } as const;

const messages = getMessages();
const text = messages.brandPage;

const EMPTY: Required<BrandProfileInput> = {
  niche: null,
  niche_details: "",
  audience: "",
  tone: null,
  tone_details: "",
  goal: null,
  platforms: [],
};

/** «Бренд»: профиль канала. Сохраняется целиком; учитывается в разборах и тренере. */
export function BrandForm() {
  const userId = useUserId();
  const queryClient = useQueryClient();
  const brand = useQuery({
    queryKey: [BRAND_QUERY_KEY, userId],
    queryFn: async () => {
      const token = await getBrowserAccessToken();
      if (!token) {
        throw new Error(messages.home.errors.sessionExpired);
      }
      const result = await getBrand(token);
      if (!result.ok) {
        throw new Error(result.message);
      }
      return result.data;
    },
  });
  // null — пользователь ещё не правил форму: показываем сохранённый профиль.
  const [draft, setDraft] = useState<Required<BrandProfileInput> | null>(null);
  const [pending, setPending] = useState(false);
  const [status, setStatus] = useState<{ ok: boolean; message: string } | null>(null);

  if (brand.isPending) {
    return (
      <div className="surface space-y-4 p-5 md:p-6" aria-busy="true">
        <Skeleton className="h-6 w-40" />
        <Skeleton className="h-10 w-full" />
        <Skeleton className="h-24 w-full" />
      </div>
    );
  }
  if (brand.isError) {
    return (
      <p role="alert" className="text-danger surface p-5 text-sm">
        {text.loadError}
      </p>
    );
  }

  const saved = brand.data;
  const value: Required<BrandProfileInput> = draft ?? {
    niche: saved.niche ?? null,
    niche_details: saved.niche_details ?? "",
    audience: saved.audience ?? "",
    tone: saved.tone ?? null,
    tone_details: saved.tone_details ?? "",
    goal: saved.goal ?? null,
    platforms: saved.platforms ?? [],
  };

  function change(patch: Partial<BrandProfileInput>) {
    setStatus(null);
    setDraft({ ...EMPTY, ...value, ...patch });
  }

  async function save(event: FormEvent) {
    event.preventDefault();
    setPending(true);
    setStatus(null);
    const token = await getBrowserAccessToken();
    const result = token
      ? await updateBrand(token, value)
      : { ok: false as const, status: null, message: messages.home.errors.sessionExpired };
    setPending(false);
    if (!result.ok) {
      setStatus({ ok: false, message: result.message });
      return;
    }
    queryClient.setQueryData([BRAND_QUERY_KEY, userId], result.data);
    setDraft(null);
    setStatus({ ok: true, message: text.saved });
  }

  return (
    <form onSubmit={save} className="surface surface-glow animate-rise-in space-y-7 p-5 md:p-6">
      <Group title={text.nicheTitle} role="radiogroup">
        {NICHES.map((item) => (
          <ChoiceChip
            key={item}
            label={text.niches[item]}
            layoutGroup="brand-niche"
            selected={value.niche === item}
            onClick={() => change({ niche: value.niche === item ? null : item })}
          />
        ))}
      </Group>
      <Field
        id="brand-niche-details"
        label={text.nicheDetails}
        value={value.niche_details}
        max={LIMITS.niche_details}
        placeholder={text.nicheDetailsPlaceholder}
        onChange={(niche_details) => change({ niche_details })}
      />

      <div>
        <label htmlFor="brand-audience" className="text-base font-semibold">
          {text.audienceTitle}
        </label>
        <p className="text-muted-foreground mt-1 text-sm">{text.audienceHint}</p>
        <textarea
          id="brand-audience"
          value={value.audience}
          maxLength={LIMITS.audience}
          rows={3}
          placeholder={text.audiencePlaceholder}
          onChange={(event) => change({ audience: event.target.value })}
          className={cn(
            "rounded-control border-border bg-card text-card-foreground hover:border-input mt-3 w-full resize-y border px-4 py-3 text-sm transition-[border-color,box-shadow] duration-200",
            "placeholder:text-muted-foreground focus-visible:border-primary focus-visible:ring-primary/15 focus-visible:ring-4 focus-visible:outline-none",
          )}
        />
        <Counter count={value.audience.length} max={LIMITS.audience} />
      </div>

      <Group title={text.toneTitle} role="radiogroup">
        {TONES.map((item) => (
          <ChoiceChip
            key={item}
            label={text.tones[item]}
            layoutGroup="brand-tone"
            selected={value.tone === item}
            onClick={() => change({ tone: value.tone === item ? null : item })}
          />
        ))}
      </Group>
      <Field
        id="brand-tone-details"
        label={text.toneDetails}
        value={value.tone_details}
        max={LIMITS.tone_details}
        placeholder={text.toneDetailsPlaceholder}
        onChange={(tone_details) => change({ tone_details })}
      />

      <Group title={text.goalTitle} role="radiogroup">
        {GOALS.map((item) => (
          <ChoiceChip
            key={item}
            label={text.goals[item]}
            layoutGroup="brand-goal"
            selected={value.goal === item}
            onClick={() => change({ goal: value.goal === item ? null : item })}
          />
        ))}
      </Group>

      <Group title={text.platformsTitle} role="group">
        {PLATFORMS.map((item) => {
          const selected = value.platforms.includes(item);
          return (
            <ChoiceChip
              key={item}
              multiple
              label={messages.onboarding.platforms[item]}
              selected={selected}
              onClick={() =>
                change({
                  platforms: selected
                    ? value.platforms.filter((platform) => platform !== item)
                    : [...value.platforms, item],
                })
              }
            />
          );
        })}
      </Group>

      <div className="flex flex-col gap-3 sm:flex-row sm:items-center">
        <Button type="submit" disabled={pending}>
          {pending ? <LoaderCircle className="h-4 w-4 animate-spin" aria-hidden="true" /> : null}
          {text.save}
        </Button>
        <p className="text-muted-foreground text-xs">{text.usedBy}</p>
      </div>
      {status ? (
        <p
          role={status.ok ? "status" : "alert"}
          className={status.ok ? "text-success text-sm" : "text-danger text-sm"}
        >
          {status.message}
        </p>
      ) : null}
    </form>
  );
}

function Group({
  title,
  role,
  children,
}: {
  title: string;
  role: "radiogroup" | "group";
  children: ReactNode;
}) {
  return (
    <fieldset>
      <legend className="text-base font-semibold">{title}</legend>
      <div role={role} aria-label={title} className="mt-3 flex flex-wrap gap-2">
        {children}
      </div>
    </fieldset>
  );
}

function Field({
  id,
  label,
  value,
  max,
  placeholder,
  onChange,
}: {
  id: string;
  label: string;
  value: string;
  max: number;
  placeholder: string;
  onChange: (value: string) => void;
}) {
  return (
    <div className="-mt-3">
      <label htmlFor={id} className="text-muted-foreground text-sm">
        {label}
      </label>
      <Input
        id={id}
        value={value}
        maxLength={max}
        placeholder={placeholder}
        onChange={(event) => onChange(event.target.value)}
        className="mt-1.5"
      />
    </div>
  );
}

function Counter({ count, max }: { count: number; max: number }) {
  return (
    <p className="text-muted-foreground mt-1 text-right text-xs" aria-live="polite">
      {formatMessage(text.counter, { count, max })}
    </p>
  );
}
