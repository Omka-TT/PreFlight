"use client";

import { AnimatePresence, motion } from "framer-motion";
import { Ellipsis } from "lucide-react";
import Link from "next/link";
import { usePathname } from "next/navigation";
import { useEffect, useState } from "react";

import { NAV_ITEMS, type NavItem } from "@/components/shell/nav-items";
import { getMessages } from "@/lib/i18n";
import { isActivePath } from "@/lib/navigation";
import { cn } from "@/lib/utils";

/** На панели — главные разделы; остальные — под «Ещё» (7 пунктов не помещались в 360 px). */
export const MOBILE_PRIMARY: readonly NavItem["key"][] = ["home", "projects", "coach", "billing"];

const itemClass =
  "focus-visible:ring-ring flex min-h-14 flex-1 flex-col items-center justify-center gap-1 px-1 text-[11px] font-medium transition-colors duration-200 focus-visible:ring-2 focus-visible:outline-none focus-visible:ring-inset";

/** Нижняя навигация на телефоне (вместо сайдбара). */
export function MobileNav() {
  const pathname = usePathname();
  const messages = getMessages();
  const [moreOpen, setMoreOpen] = useState(false);
  const primary = NAV_ITEMS.filter((item) => MOBILE_PRIMARY.includes(item.key));
  const more = NAV_ITEMS.filter((item) => !MOBILE_PRIMARY.includes(item.key));
  const moreActive = more.some((item) => isActivePath(pathname, item.href));

  // Переход на другую страницу закрывает «Ещё».
  const [openedAt, setOpenedAt] = useState(pathname);
  if (openedAt !== pathname) {
    setOpenedAt(pathname);
    setMoreOpen(false);
  }

  useEffect(() => {
    if (!moreOpen) return;
    const onKey = (event: KeyboardEvent) => {
      if (event.key === "Escape") setMoreOpen(false);
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [moreOpen]);

  return (
    <>
      <AnimatePresence>
        {moreOpen ? (
          <motion.div
            key="more"
            className="fixed inset-0 z-40 md:hidden"
            onClick={() => setMoreOpen(false)}
            initial={{ opacity: 0 }}
            animate={{ opacity: 1 }}
            exit={{ opacity: 0 }}
            transition={{ duration: 0.15 }}
          >
            <motion.div
              id="mobile-more"
              className="popover absolute inset-x-3 bottom-[calc(4rem+env(safe-area-inset-bottom))] origin-bottom p-2"
              onClick={(event) => event.stopPropagation()}
              initial={{ opacity: 0, y: 16, scale: 0.97 }}
              animate={{ opacity: 1, y: 0, scale: 1 }}
              exit={{ opacity: 0, y: 16, scale: 0.97 }}
              transition={{ duration: 0.2, ease: [0.16, 1, 0.3, 1] }}
            >
              <ul>
                {more.map(({ key, href, icon: Icon, soon }) => {
                  const active = isActivePath(pathname, href);
                  return (
                    <li key={key}>
                      <Link
                        href={href}
                        aria-current={active ? "page" : undefined}
                        className={cn(
                          "rounded-control focus-visible:ring-ring flex min-h-12 items-center gap-3 px-3 text-sm font-medium focus-visible:ring-2 focus-visible:outline-none",
                          active ? "bg-primary-soft text-primary" : "hover:bg-muted",
                        )}
                      >
                        <Icon className="h-5 w-5" aria-hidden="true" />
                        {messages.nav[key]}
                        {soon ? (
                          <span className="bg-muted text-muted-foreground ml-auto rounded-full px-2 py-0.5 text-[11px]">
                            {messages.nav.soon}
                          </span>
                        ) : null}
                      </Link>
                    </li>
                  );
                })}
              </ul>
            </motion.div>
          </motion.div>
        ) : null}
      </AnimatePresence>
      <nav
        aria-label={messages.nav.main}
        className="border-border bg-sidebar fixed inset-x-0 bottom-0 z-40 flex border-t pb-[env(safe-area-inset-bottom)] md:hidden"
      >
        {primary.map(({ key, href, icon: Icon }) => {
          const active = isActivePath(pathname, href);
          return (
            <Link
              key={key}
              href={href}
              aria-current={active ? "page" : undefined}
              className={cn(itemClass, active ? "text-primary" : "text-muted-foreground")}
            >
              <Icon className="h-5 w-5" aria-hidden="true" />
              {messages.nav[key]}
            </Link>
          );
        })}
        <button
          type="button"
          aria-expanded={moreOpen}
          aria-controls="mobile-more"
          onClick={() => setMoreOpen((value) => !value)}
          className={cn(
            itemClass,
            "cursor-pointer",
            moreOpen || moreActive ? "text-primary" : "text-muted-foreground",
          )}
        >
          <Ellipsis className="h-5 w-5" aria-hidden="true" />
          {messages.nav.more}
        </button>
      </nav>
    </>
  );
}
