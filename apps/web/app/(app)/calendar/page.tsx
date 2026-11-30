import { CalendarDays } from "lucide-react";

import { getServerMessages } from "@/lib/locale-server";
import { ComingSoon } from "@/components/coming-soon";

export default async function CalendarPage() {
  const messages = await getServerMessages();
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
