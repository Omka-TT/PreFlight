import type { LucideIcon } from "lucide-react";

import { EmptyState } from "@/components/empty-state";

interface SectionPageProps {
  title: string;
  icon: LucideIcon;
  emptyTitle: string;
  emptyDescription: string;
}

/** Страница раздела с заголовком и пустым состоянием. */
export function SectionPage({ title, icon, emptyTitle, emptyDescription }: SectionPageProps) {
  return (
    <div className="mx-auto w-full max-w-5xl">
      <h1 className="text-2xl font-semibold tracking-tight">{title}</h1>
      <div className="mt-6">
        <EmptyState icon={icon} title={emptyTitle} description={emptyDescription} />
      </div>
    </div>
  );
}
