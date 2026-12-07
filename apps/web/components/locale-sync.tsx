"use client";

import { useQuery } from "@tanstack/react-query";
import { useEffect } from "react";

import { useChangeLocale } from "@/components/locale-switcher";
import { LOCALE_COOKIE, currentLocale, isLocale } from "@/lib/i18n";
import { meQueryOptions } from "@/lib/me-query";
import { browserMeDeps } from "@/lib/me-query.browser";

/**
 * На новом устройстве (языка в cookie ещё нет) — язык из профиля, если он другой. Выбранный на
 * этом устройстве язык (cookie) главнее: его сохраняет в профиль переключатель.
 */
export function LocaleSync({ userId }: { userId: string }) {
  const me = useQuery(meQueryOptions(userId, browserMeDeps));
  const saved = me.data?.locale;
  const [, changeLocale] = useChangeLocale();

  useEffect(() => {
    const chosen = document.cookie.split("; ").some((item) => item.startsWith(`${LOCALE_COOKIE}=`));
    if (!chosen && isLocale(saved) && saved !== currentLocale()) {
      void changeLocale(saved, false);
    }
  }, [saved, changeLocale]);

  return null;
}
