import type { Metadata } from "next";

import { Landing } from "@/components/landing/landing";
import { getApiBaseUrl } from "@/lib/api-client";
import type { PublicPlans } from "@/lib/api-types";
import { getServerMessages } from "@/lib/locale-server";

export async function generateMetadata(): Promise<Metadata> {
  const text = (await getServerMessages()).landing;
  return { title: text.metaTitle, description: text.metaDescription };
}

// Цены и лимиты — из config/plans.yaml через API; страница обновляется раз в 5 минут.
export const revalidate = 300;

async function loadPlans(): Promise<PublicPlans | null> {
  try {
    // На сервере — напрямую к API внутри сети Docker, без круга через внешний домен.
    const base = process.env.API_INTERNAL_URL || getApiBaseUrl();
    const response = await fetch(`${base}/api/v1/public/plans`, {
      next: { revalidate },
      signal: AbortSignal.timeout(3000),
    });
    return response.ok ? ((await response.json()) as PublicPlans) : null;
  } catch {
    // API не ответил — лендинг всё равно открывается, без чисел в тарифах.
    return null;
  }
}

/** Главная для гостей: лендинг. Вошедших proxy.ts сразу ведёт в /home. */
export default async function RootPage() {
  return <Landing plans={await loadPlans()} />;
}
