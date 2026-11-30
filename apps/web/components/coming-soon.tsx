"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { CalendarDays, Check, LoaderCircle, Palette } from "lucide-react";

import { StaggerItem, StaggerList } from "@/components/motion";
import { Button } from "@/components/ui/button";
import { addInterest, getInterest } from "@/lib/api-client";
import type { Feature, Interest } from "@/lib/api-types";
import { getMessages } from "@/lib/i18n";
import { getBrowserAccessToken } from "@/lib/supabase/token";

const messages = getMessages();
const text = messages.comingSoon;

export const INTEREST_QUERY_KEY = "interest";

async function token(): Promise<string> {
  const value = await getBrowserAccessToken();
  if (!value) throw new Error(messages.home.errors.sessionExpired);
  return value;
}

interface ComingSoonProps {
  feature: Feature;
  title: string;
  description: string;
  points: readonly string[];
}

/**
 * Раздел, которого ещё нет: что в нём будет и «Хочу, сообщите». Никакой имитации работы:
 * ни кнопок-пустышек, ни выдуманных данных. Нажатие пишется в feature_interest.
 */
// Иконка — по разделу здесь: функцию-компонент нельзя передать из серверной страницы.
const ICONS = { calendar: CalendarDays, brand: Palette } as const;

export function ComingSoon({ feature, title, description, points }: ComingSoonProps) {
  const Icon = ICONS[feature];
  const queryClient = useQueryClient();
  const interest = useQuery({
    queryKey: [INTEREST_QUERY_KEY],
    queryFn: async (): Promise<Interest> => {
      const result = await getInterest(await token());
      if (!result.ok) throw new Error(result.message);
      return result.data;
    },
  });
  const add = useMutation({
    mutationFn: async () => {
      const result = await addInterest(await token(), feature);
      if (!result.ok) throw new Error(result.message);
      return result.data;
    },
    onSuccess: (data) => queryClient.setQueryData([INTEREST_QUERY_KEY], data),
  });
  const done = interest.data?.features.includes(feature) ?? false;

  return (
    <div className="mx-auto w-full max-w-5xl">
      <div className="flex items-center gap-3">
        <h1 className="text-2xl font-semibold tracking-tight">{title}</h1>
        <span className="bg-primary-soft text-primary rounded-full px-2.5 py-0.5 text-xs font-medium">
          {messages.nav.soon}
        </span>
      </div>
      <section className="surface animate-rise-in mt-6 max-w-2xl p-6 md:p-8">
        <div className="bg-primary-soft text-primary flex h-12 w-12 items-center justify-center rounded-full">
          <Icon className="h-6 w-6" aria-hidden="true" />
        </div>
        <p className="mt-4">{description}</p>
        <h2 className="mt-5 text-sm font-semibold">{text.whatWillBe}</h2>
        <StaggerList className="mt-2 space-y-2">
          {points.map((point) => (
            <StaggerItem key={point} className="flex gap-2 text-sm">
              <Check className="text-primary mt-0.5 h-4 w-4 shrink-0" aria-hidden="true" />
              {point}
            </StaggerItem>
          ))}
        </StaggerList>
        <div className="mt-6 flex flex-wrap items-center gap-3">
          {done ? (
            <p role="status" className="text-success flex items-center gap-2 text-sm font-medium">
              <Check className="h-4 w-4" aria-hidden="true" />
              {text.done}
            </p>
          ) : (
            <Button disabled={add.isPending || interest.isPending} onClick={() => add.mutate()}>
              {add.isPending ? (
                <LoaderCircle className="h-4 w-4 animate-spin" aria-hidden="true" />
              ) : null}
              {text.button}
            </Button>
          )}
          {add.isError ? (
            <p role="alert" className="text-danger text-sm">
              {text.error}
            </p>
          ) : null}
        </div>
      </section>
    </div>
  );
}
