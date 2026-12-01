import Link from "next/link";

import { formatMessage, getMessages } from "@/lib/i18n";

const messages = getMessages();
const text = messages.legal;
// Дата редакции черновика; меняется вместе с текстом.
const UPDATED = "29.11.2026";

type Document = (typeof text)["terms"];

/**
 * Условия и политика (черновики). Продавец и почта — из переменных окружения: владелец
 * решит позже, без правки кода.
 */
export function LegalPage({
  document,
  onlyRussianNote,
}: {
  document: Document;
  /** Пометка на языке пользователя (ky, en): документ пока только на русском. */
  onlyRussianNote?: string;
}) {
  const values = {
    seller: process.env.NEXT_PUBLIC_SELLER_NAME || text.sellerUnknown,
    email: process.env.NEXT_PUBLIC_SUPPORT_EMAIL || text.emailUnknown,
  };
  return (
    <main className="mx-auto w-full max-w-3xl px-4 py-10 md:py-16">
      <Link
        href="/"
        className="text-muted-foreground hover:text-foreground inline-flex min-h-10 items-center text-sm"
      >
        ← {text.back}
      </Link>
      <article className="surface animate-rise-in mt-4 p-6 md:p-10">
        {onlyRussianNote ? (
          <p className="bg-primary-soft text-primary rounded-control mb-3 px-3 py-2 text-sm">
            {onlyRussianNote}
          </p>
        ) : null}
        <p className="bg-warning/10 text-warning rounded-control px-3 py-2 text-sm font-medium">
          {text.draft}
        </p>
        <h1 className="mt-6 text-2xl font-semibold tracking-tight">{document.title}</h1>
        <p className="text-muted-foreground mt-1 text-sm">
          {formatMessage(text.updated, { date: UPDATED })}
        </p>
        {document.sections.map((section) => (
          <section key={section.title} className="mt-8">
            <h2 className="text-lg font-semibold">{section.title}</h2>
            {section.paragraphs.map((paragraph) => (
              <p key={paragraph} className="mt-3 text-sm leading-relaxed">
                {formatMessage(paragraph, values)}
              </p>
            ))}
          </section>
        ))}
      </article>
    </main>
  );
}
