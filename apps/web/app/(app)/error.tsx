"use client";

import { CircleAlert } from "lucide-react";
import { useEffect } from "react";

import { EmptyState } from "@/components/empty-state";
import { Button } from "@/components/ui/button";
import { getMessages } from "@/lib/i18n";

export default function AppError({
  error,
  reset,
}: {
  error: Error & { digest?: string };
  reset: () => void;
}) {
  const messages = getMessages();

  useEffect(() => {
    console.error(error);
  }, [error]);

  return (
    <div role="alert" className="mx-auto w-full max-w-5xl">
      <EmptyState
        icon={CircleAlert}
        title={messages.common.errorTitle}
        description={messages.common.errorDescription}
        action={<Button onClick={reset}>{messages.common.retry}</Button>}
      />
    </div>
  );
}
