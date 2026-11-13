import { formatMessage, getMessages } from "@/lib/i18n";

const DEFAULT_API_URL = "http://localhost:8000";

export default function HomePage() {
  const messages = getMessages();
  const apiUrl = process.env.NEXT_PUBLIC_API_URL || DEFAULT_API_URL;
  const healthUrl = `${apiUrl}/api/v1/health`;

  return (
    <main className="flex min-h-screen items-center justify-center p-6">
      <section className="border-border bg-card w-full max-w-md rounded-2xl border p-8 text-center">
        <p className="text-muted text-sm">{messages.app.name}</p>
        <h1 className="mt-2 text-2xl font-semibold">{messages.bootstrap.title}</h1>
        <p className="text-muted mt-3 text-sm">{messages.bootstrap.subtitle}</p>
        <p className="text-muted mt-6 text-xs break-all">
          {formatMessage(messages.bootstrap.apiHint, { url: healthUrl })}
        </p>
      </section>
    </main>
  );
}
