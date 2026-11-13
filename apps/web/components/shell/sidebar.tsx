"use client";

import { PanelLeftClose, PanelLeftOpen } from "lucide-react";
import Link from "next/link";
import { usePathname } from "next/navigation";
import { useState } from "react";

import { NAV_ITEMS } from "@/components/shell/nav-items";
import { UsageMeter, type UsageInfo } from "@/components/shell/usage-meter";
import { Button } from "@/components/ui/button";
import { getMessages } from "@/lib/i18n";
import { isActivePath } from "@/lib/navigation";
import { cn } from "@/lib/utils";

/** Левый сайдбар для экранов от планшета и шире. На телефоне его заменяет MobileNav. */
export function Sidebar({ usage }: { usage: UsageInfo | null }) {
  const pathname = usePathname();
  const [collapsed, setCollapsed] = useState(false);
  const messages = getMessages();
  const toggleLabel = collapsed ? messages.nav.expand : messages.nav.collapse;

  return (
    <aside
      className={cn(
        "border-border bg-sidebar sticky top-0 hidden h-screen shrink-0 flex-col border-r p-3 transition-[width] duration-200 md:flex",
        collapsed ? "w-[72px]" : "w-60",
      )}
    >
      <div
        className={cn("flex h-12 items-center", collapsed ? "justify-center" : "justify-between")}
      >
        {collapsed ? null : (
          <Link href="/home" className="px-2 text-lg font-semibold tracking-tight">
            {messages.app.name}
          </Link>
        )}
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
        {NAV_ITEMS.map(({ key, href, icon: Icon }) => {
          const active = isActivePath(pathname, href);
          return (
            <Link
              key={key}
              href={href}
              aria-current={active ? "page" : undefined}
              title={collapsed ? messages.nav[key] : undefined}
              className={cn(
                "rounded-control focus-visible:ring-ring flex h-10 items-center gap-3 px-3 text-sm font-medium transition duration-200 focus-visible:ring-2 focus-visible:outline-none",
                collapsed && "justify-center px-0",
                active
                  ? "bg-muted text-foreground"
                  : "text-muted-foreground hover:bg-muted hover:text-foreground",
              )}
            >
              <Icon className="h-5 w-5 shrink-0" aria-hidden="true" />
              <span className={cn(collapsed && "sr-only")}>{messages.nav[key]}</span>
            </Link>
          );
        })}
      </nav>

      <UsageMeter usage={usage} collapsed={collapsed} />
    </aside>
  );
}
