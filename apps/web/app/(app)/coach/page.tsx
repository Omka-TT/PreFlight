import { CoachChat } from "@/components/coach/coach-chat";
import { getMessages } from "@/lib/i18n";

export default function CoachPage() {
  const section = getMessages().sections.coach;
  return (
    <div className="mx-auto flex w-full max-w-3xl flex-col">
      <h1 className="text-2xl font-semibold tracking-tight">{section.title}</h1>
      <p className="text-muted-foreground mt-2 text-sm">{section.description}</p>
      <div className="surface mt-6 flex h-[calc(100dvh-19rem)] min-h-[360px] flex-col md:h-[70vh] md:min-h-[420px]">
        <CoachChat className="flex-1" projectId={null} />
      </div>
    </div>
  );
}
