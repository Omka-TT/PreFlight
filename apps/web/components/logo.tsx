import Link from "next/link";

import { getMessages } from "@/lib/i18n";
import { cn } from "@/lib/utils";

/** Логотип PreFlight: нажатие ведёт на главную (/home; на лендинге — наверх, «/»). */
export function Logo({
  withName = true,
  className,
  href = "/home",
}: {
  withName?: boolean;
  className?: string;
  href?: string;
}) {
  const name = getMessages().app.name;
  return (
    <Link
      href={href}
      aria-label={name}
      className={cn(
        "group/logo focus-visible:ring-ring inline-flex min-h-10 items-center gap-2.5 rounded-lg focus-visible:ring-2 focus-visible:outline-none",
        className,
      )}
    >
      {/* eslint-disable-next-line @next/next/no-img-element */}
      <img
        src="/logo.png"
        alt=""
        width={32}
        height={32}
        className="h-8 w-8 shrink-0 rounded-[24%] transition-transform duration-200 ease-out group-hover/logo:scale-105 group-active/logo:scale-95"
      />
      {withName ? <span className="text-lg font-semibold tracking-tight">{name}</span> : null}
    </Link>
  );
}
