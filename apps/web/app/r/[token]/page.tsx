import type { Metadata } from "next";

import { PublicReport } from "@/components/public/public-report";

// Ссылка на отчёт не должна попадать в поисковики.
export const metadata: Metadata = { robots: { index: false, follow: false } };

export default async function PublicReportPage({ params }: { params: Promise<{ token: string }> }) {
  const { token } = await params;
  return (
    <main className="mx-auto w-full max-w-3xl px-4 py-10">
      <PublicReport token={token} />
    </main>
  );
}
