import { CalendarDays } from "lucide-react";

import { SectionPage } from "@/components/section-page";
import { getMessages } from "@/lib/i18n";

export default function CalendarPage() {
  const section = getMessages().sections.calendar;
  return (
    <SectionPage
      title={section.title}
      icon={CalendarDays}
      emptyTitle={section.emptyTitle}
      emptyDescription={section.emptyDescription}
    />
  );
}
