import { CalendarDays } from "lucide-react";

import { ComingSoon } from "@/components/coming-soon";
import { getMessages } from "@/lib/i18n";

export default function CalendarPage() {
  const messages = getMessages();
  const copy = messages.comingSoon.calendar;
  return (
    <ComingSoon
      feature="calendar"
      title={messages.sections.calendar.title}
      icon={CalendarDays}
      description={copy.description}
      points={copy.points}
    />
  );
}
