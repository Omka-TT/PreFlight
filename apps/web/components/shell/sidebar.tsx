"use client";

import { PanelLeftClose, PanelLeftOpen } from "lucide-react";
import Link from "next/link";
import { usePathname } from "next/navigation";
import { useState } from "react";

import { Logo } from "@/components/logo";
import { NAV_ITEMS } from "@/components/shell/nav-items";
import { UsageMeter } from "@/components/shell/usage-meter";
import { Button } from "@/components/ui/button";
import { getMessages } from "@/lib/i18n";
import { isActivePath } from "@/lib/navigation";
import { cn } from "@/lib/utils";

/** Левый сайдбар для экранов от планшета и шире. На телефоне его заменяет MobileNav. */
export function Sidebar({ userId }: { userId: string }) {
  const pathname = usePathname();
  const [collapsed, setCollapsed] = useState(false);
  const messages = getMessages();
  const toggleLabel = collapsed ? messages.nav.expand : messages.nav.collapse;

  return (
    <aside
      className={cn(
        "bg-sidebar sticky top-0 hidden h-screen shrink-0 flex-col p-3 shadow-[1px_0_0_var(--hairline)] transition-[width] duration-250 ease-out md:flex",
        collapsed ? "w-[72px]" : "w-60",
      )}
    >
      <div
        className={cn(
          "flex items-center",
          collapsed ? "flex-col gap-2 py-1" : "h-12 justify-between",
        )}
      >
        <Logo withName={!collapsed} className="px-1" />
        <Button
          variant="ghost"
          size="icon"
          aria-label={toggleLabel}
          aria-expanded={!collapsed}
          title={toggleLabel}
          onClick={() => setCollapsed((value) => !value)}
        >
          {collapsed ? (
            <PanelLeftOpen className="h-5 w-5" aria-hidden="true" />
          ) : (
            <PanelLeftClose className="h-5 w-5" aria-hidden="true" />
          )}
        </Button>
      </div>

      <nav aria-label={messages.nav.main} className="mt-4 flex flex-1 flex-col gap-1">
        {NAV_ITEMS.map(({ key, href, icon: Icon, soon }) => {
          const active = isActivePath(pathname, href);
          return (
            <Link
              key={key}
              href={href}
              aria-current={active ? "page" : undefined}
              title={collapsed ? messages.nav[key] : undefined}
              className={cn(
                "group/nav rounded-control focus-visible:ring-ring relative flex h-10 items-center gap-3 px-3 text-sm font-medium transition-colors duration-200 focus-visible:ring-2 focus-visible:outline-none focus-visible:ring-inset",
                collapsed && "justify-center px-0",
                active
                  ? "from-primary/20 text-primary before:bg-primary bg-linear-to-r to-transparent before:absolute before:inset-y-2 before:-left-3 before:w-1 before:rounded-r-full before:shadow-[0_0_12px_2px_var(--glow-ring)]"
                  : "text-muted-foreground hover:bg-muted hover:text-foreground",
              )}
            >
              <Icon
                className="h-5 w-5 shrink-0 transition-transform duration-200 ease-out group-hover/nav:scale-110"
                aria-hidden="true"
              />
              <span className={cn(collapsed && "sr-only")}>{messages.nav[key]}</span>
              {soon ? (
                <span
                  className={cn(
                    "bg-muted text-muted-foreground ml-auto rounded-full px-2 py-0.5 text-[11px] font-medium",
                    collapsed && "sr-only",
                  )}
                >
                  {messages.nav.soon}
                </span>
              ) : null}
            </Link>
          );
        })}
      </nav>

      <UsageMeter userId={userId} collapsed={collapsed} />
    </aside>
  );
}
