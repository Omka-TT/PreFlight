"use client";

import { Menu, X } from "lucide-react";
import Link from "next/link";
import { useState } from "react";

import { LocaleSwitcher } from "@/components/locale-switcher";
import { Logo } from "@/components/logo";
import { getMessages } from "@/lib/i18n";
import { cn } from "@/lib/utils";

const text = getMessages().landing.nav;

export const SIGN_UP_HREF = "/login?mode=signup";

const SECTIONS = [
  { href: "#how", label: text.how },
  { href: "#features", label: text.features },
  { href: "#pricing", label: text.pricing },
] as const;

const ctaClass =
  "shine cta hover:shadow-glow focus-visible:ring-ring rounded-control inline-flex h-9 items-center justify-center px-4 text-sm font-semibold transition-[transform,box-shadow] duration-200 ease-out hover:-translate-y-0.5 focus-visible:ring-2 focus-visible:outline-none";
const linkClass =
  "text-muted-foreground hover:text-foreground focus-visible:ring-ring rounded-control px-3 py-2 text-sm transition-colors focus-visible:ring-2 focus-visible:outline-none";

/** Шапка лендинга: логотип, разделы по якорям, «Войти» и «Попробовать бесплатно». */
export function LandingNavbar() {
  const [open, setOpen] = useState(false);
  const close = () => setOpen(false);

  return (
    <header className="bg-background/70 border-hairline sticky top-0 z-40 border-b backdrop-blur-xl">
      <div className="mx-auto flex h-16 max-w-6xl items-center gap-4 px-4 sm:px-6">
        <Logo href="/" />
        <nav aria-label={text.label} className="mx-auto hidden items-center gap-1 md:flex">
          {SECTIONS.map((item) => (
            <a key={item.href} href={item.href} className={linkClass}>
              {item.label}
            </a>
          ))}
        </nav>
        <div className="ml-auto flex items-center gap-2 md:ml-0">
          <LocaleSwitcher compact />
          <Link href="/login" className={cn(linkClass, "hidden sm:inline-flex")}>
            {text.signIn}
          </Link>
          <Link href={SIGN_UP_HREF} className={cn(ctaClass, "hidden sm:inline-flex")}>
            {text.tryFree}
          </Link>
          <button
            type="button"
            aria-expanded={open}
            aria-controls="landing-menu"
            aria-label={open ? text.closeMenu : text.openMenu}
            onClick={() => setOpen((value) => !value)}
            className="text-foreground focus-visible:ring-ring rounded-control inline-flex h-11 w-11 items-center justify-center focus-visible:ring-2 focus-visible:outline-none md:hidden"
          >
            {open ? (
              <X className="h-5 w-5" aria-hidden="true" />
            ) : (
              <Menu className="h-5 w-5" aria-hidden="true" />
            )}
          </button>
        </div>
      </div>
      {open ? (
        <nav
          id="landing-menu"
          aria-label={text.label}
          className="border-hairline animate-rise-in border-t px-4 pt-2 pb-4 md:hidden"
        >
          <ul className="flex flex-col">
            {SECTIONS.map((item) => (
              <li key={item.href}>
                <a href={item.href} onClick={close} className={cn(linkClass, "block py-3")}>
                  {item.label}
                </a>
              </li>
            ))}
          </ul>
          <div className="mt-3 grid gap-2">
            <Link
              href="/login"
              onClick={close}
              className="surface rounded-control flex h-10 items-center justify-center text-sm font-medium"
            >
              {text.signIn}
            </Link>
            <Link href={SIGN_UP_HREF} onClick={close} className={cn(ctaClass, "h-10")}>
              {text.tryFree}
            </Link>
          </div>
        </nav>
      ) : null}
    </header>
  );
}
