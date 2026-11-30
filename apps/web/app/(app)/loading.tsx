import { getServerMessages } from "@/lib/locale-server";
import { Skeleton } from "@/components/ui/skeleton";

export default async function AppLoading() {
  const messages = await getServerMessages();
  return (
    <div role="status" aria-label={messages.common.loading} className="mx-auto w-full max-w-5xl">
      <Skeleton className="h-8 w-48" />
      <Skeleton className="rounded-card mt-6 h-64 w-full" />
    </div>
  );
}
