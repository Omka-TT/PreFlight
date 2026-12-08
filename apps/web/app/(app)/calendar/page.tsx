import { CalendarView } from "@/components/calendar/calendar-view";
import { getServerMessages } from "@/lib/locale-server";

/** «Календарь»: контент-план публикаций с баллом проверенных роликов. */
export default async function CalendarPage() {
  const messages = await getServerMessages();
  return (
    <div className="mx-auto w-full max-w-6xl space-y-5">
      <div>
        <h1 className="text-2xl font-semibold tracking-tight">
          {messages.sections.calendar.title}
        </h1>
        <p className="text-muted-foreground mt-2 text-sm">{messages.calendarPage.subtitle}</p>
      </div>
      <CalendarView />
    </div>
  );
}
