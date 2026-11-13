import { Search } from "lucide-react";

import { UserMenu } from "@/components/shell/user-menu";
import { ThemeToggle } from "@/components/theme-toggle";
import { Input } from "@/components/ui/input";
import { getMessages } from "@/lib/i18n";

/** Верхняя панель: поиск по проектам, переключатель темы, профиль. */
export function Topbar({ email }: { email: string | null }) {
  const messages = getMessages();

  return (
    <header className="border-border bg-background/80 sticky top-0 z-30 flex h-16 items-center gap-3 border-b px-4 backdrop-blur md:px-8">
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
        <ThemeToggle />
        <UserMenu email={email} />
      </div>
    </header>
  );
}
