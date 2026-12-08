import { Compass } from "lucide-react";
import Link from "next/link";

import { getServerMessages } from "@/lib/locale-server";

/** Несуществующий адрес: своя страница на языке пользователя вместо стандартной «404». */
export default async function NotFound() {
  const messages = await getServerMessages();
  const text = messages.notFound;
  return (
    <main className="flex min-h-screen flex-col items-center justify-center px-4 text-center">
      <div className="surface animate-rise-in flex w-full max-w-md flex-col items-center px-6 py-12">
        <span className="bg-primary-soft text-primary flex h-14 w-14 items-center justify-center rounded-full">
          <Compass className="h-6 w-6" aria-hidden="true" />
        </span>
        <p className="text-muted-foreground mt-4 text-sm font-semibold tracking-widest">404</p>
        <h1 className="mt-1 text-2xl font-semibold tracking-tight">{text.title}</h1>
        <p className="text-muted-foreground mt-2 text-sm">{text.description}</p>
        <Link
          href="/"
          className="cta shine focus-visible:ring-ring rounded-control mt-6 inline-flex h-11 items-center px-5 text-sm font-medium focus-visible:ring-2 focus-visible:outline-none"
        >
          {text.back}
        </Link>
      </div>
    </main>
  );
}
