import { Skeleton } from "@/components/ui/skeleton";
import { getMessages } from "@/lib/i18n";

export default function AppLoading() {
  return (
    <div
      role="status"
      aria-label={getMessages().common.loading}
      className="mx-auto w-full max-w-5xl"
    >
      <Skeleton className="h-8 w-48" />
      <Skeleton className="rounded-card mt-6 h-64 w-full" />
    </div>
  );
}
