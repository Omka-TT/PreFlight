import { CoachChat } from "@/components/coach/coach-chat";
import { getMessages } from "@/lib/i18n";

export default function CoachPage() {
  const section = getMessages().sections.coach;
  return (
    <div className="mx-auto flex w-full max-w-3xl flex-col">
      <h1 className="text-2xl font-semibold tracking-tight">{section.title}</h1>
      <p className="text-muted-foreground mt-2 text-sm">{section.description}</p>
      <div className="rounded-card border-border bg-card mt-6 flex h-[70vh] min-h-[420px] flex-col border">
        <CoachChat className="flex-1" projectId={null} />
      </div>
    </div>
  );
}
