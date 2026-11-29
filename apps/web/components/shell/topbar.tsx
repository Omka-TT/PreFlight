import { Search } from "lucide-react";

import { Logo } from "@/components/logo";
import { UserMenu } from "@/components/shell/user-menu";
import { Input } from "@/components/ui/input";
import { getMessages } from "@/lib/i18n";

/** Верхняя панель: поиск по проектам и профиль. */
export function Topbar({ userId, email }: { userId: string; email: string | null }) {
  const messages = getMessages();

  return (
    <header className="bg-background/75 sticky top-0 z-30 flex h-16 items-center gap-3 px-4 shadow-[0_1px_0_var(--hairline)] backdrop-blur-md backdrop-saturate-150 md:px-8">
      {/* На телефоне сайдбара нет: логотип в верхней панели. */}
      <Logo withName={false} className="md:hidden" />
      <form action="/projects" role="search" className="relative max-w-md flex-1">
        <Search
          className="text-muted-foreground pointer-events-none absolute top-1/2 left-3 h-4 w-4 -translate-y-1/2"
          aria-hidden="true"
        />
        <Input
          type="search"
          name="q"
          aria-label={messages.topbar.searchLabel}
          placeholder={messages.topbar.searchPlaceholder}
          className="h-10 pl-9"
        />
      </form>
      <div className="ml-auto flex items-center gap-1">
        <UserMenu userId={userId} email={email} />
      </div>
    </header>
  );
}
