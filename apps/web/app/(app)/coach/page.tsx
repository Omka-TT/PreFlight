import { getServerMessages } from "@/lib/locale-server";
import { CoachChat } from "@/components/coach/coach-chat";

export default async function CoachPage() {
  const section = (await getServerMessages()).sections.coach;
  return (
    <div className="mx-auto flex w-full max-w-3xl flex-col">
      <h1 className="text-2xl font-semibold tracking-tight">{section.title}</h1>
      {/* На телефоне описание скрыто: место отдаётся переписке (высота — экран без верхней
          панели 4rem, отступов страницы и нижнего меню 6rem). */}
      <p className="text-muted-foreground mt-2 hidden text-sm sm:block">{section.description}</p>
      <div className="surface mt-3 flex h-[calc(100dvh-14rem-env(safe-area-inset-bottom))] min-h-[320px] flex-col sm:mt-6 sm:h-[calc(100dvh-19rem)] md:h-[70vh] md:min-h-[420px]">
        <CoachChat className="flex-1" projectId={null} />
      </div>
    </div>
  );
}
