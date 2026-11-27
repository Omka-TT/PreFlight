"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";

import { NAV_ITEMS } from "@/components/shell/nav-items";
import { getMessages } from "@/lib/i18n";
import { isActivePath } from "@/lib/navigation";
import { cn } from "@/lib/utils";

/** Нижняя навигация на телефоне (вместо сайдбара). */
export function MobileNav() {
  const pathname = usePathname();
  const messages = getMessages();

  return (
    <nav
      aria-label={messages.nav.main}
      className="border-border bg-sidebar fixed inset-x-0 bottom-0 z-40 flex overflow-x-auto border-t md:hidden"
    >
      {NAV_ITEMS.map(({ key, href, icon: Icon, soon }) => {
        const active = isActivePath(pathname, href);
        return (
          <Link
            key={key}
            href={href}
            aria-current={active ? "page" : undefined}
            className={cn(
              "flex min-w-[72px] flex-1 flex-col items-center gap-1 px-2 py-2 text-[11px] font-medium transition duration-200",
              active ? "text-primary" : "text-muted-foreground",
            )}
          >
            <Icon className="h-5 w-5" aria-hidden="true" />
            {messages.nav[key]}
            {soon ? <span className="sr-only">, {messages.nav.soon}</span> : null}
          </Link>
        );
      })}
    </nav>
  );
}
