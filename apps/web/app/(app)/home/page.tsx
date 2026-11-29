import { HomeGreeting } from "@/components/home/greeting";
import { Uploader } from "@/components/home/uploader";
import { ProjectGrid } from "@/components/projects/project-grid";
import { getMessages } from "@/lib/i18n";

const RECENT_PROJECTS_LIMIT = 8;

export default function HomePage() {
  const messages = getMessages();

  return (
    <div className="mx-auto w-full max-w-5xl">
      <div className="mb-4">
        <HomeGreeting />
      </div>
      <Uploader />
      <h2 className="mt-10 text-lg font-semibold">{messages.home.recentTitle}</h2>
      <div className="mt-4">
        <ProjectGrid
          limit={RECENT_PROJECTS_LIMIT}
          emptyTitle={messages.sections.home.emptyTitle}
          emptyDescription={messages.sections.home.emptyDescription}
        />
      </div>
    </div>
  );
}
