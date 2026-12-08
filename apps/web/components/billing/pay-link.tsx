import { Sparkles } from "lucide-react";
import Link from "next/link";

import { getMessages } from "@/lib/i18n";
import { cn } from "@/lib/utils";

/** Кнопка на страницу «Тариф» под сообщением платной стены (ответ API 402). */
export function PayLink({ className, onClick }: { className?: string; onClick?: () => void }) {
  return (
    <Link
      href="/billing"
      onClick={onClick}
      className={cn(
        "shine cta hover:shadow-glow focus-visible:ring-ring rounded-control inline-flex h-9 items-center gap-1.5 px-4 text-sm font-semibold transition-[transform,box-shadow] duration-200 ease-out hover:-translate-y-0.5 focus-visible:ring-2 focus-visible:outline-none",
        className,
      )}
    >
      <Sparkles className="h-4 w-4" aria-hidden="true" />
      {getMessages().review.start.payButton}
    </Link>
  );
}

/** Сообщение ошибки; при 402 — с кнопкой «Оплатить». */
export function PaywallMessage({
  message,
  status,
  className,
}: {
  message: string;
  status: number | null | undefined;
  className?: string;
}) {
  return (
    <div role="alert" className={className}>
      <p className="text-danger text-sm">{message}</p>
      {status === 402 ? <PayLink className="mt-3" /> : null}
    </div>
  );
}
