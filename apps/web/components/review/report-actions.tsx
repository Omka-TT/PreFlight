"use client";

import { useMutation } from "@tanstack/react-query";
import { Download, GitCompare, Share2, Sparkles } from "lucide-react";
import type { ReactNode } from "react";

import { PaywallMessage } from "@/components/billing/pay-link";
import { Button } from "@/components/ui/button";
import { downloadMarkers } from "@/lib/api-client";
import { getMessages } from "@/lib/i18n";
import { ApiQueryError } from "@/lib/review-query";
import { getBrowserAccessToken } from "@/lib/supabase/token";

const messages = getMessages();
const text = messages.review.report;

interface ReportActionsProps {
  projectId: string;
  videoId: string;
  canCompare: boolean;
  compareOpen: boolean;
  onOpenCoach: () => void;
  onShare: () => void;
  onToggleCompare: () => void;
  /** Действия проекта: исправленная версия и повторная проверка. */
  children?: ReactNode;
}

/** Все действия отчёта одной строкой. */
export function ReportActions({
  projectId,
  videoId,
  canCompare,
  compareOpen,
  onOpenCoach,
  onShare,
  onToggleCompare,
  children,
}: ReportActionsProps) {
  const markers = useMutation({
    mutationFn: async () => {
      const token = await getBrowserAccessToken();
      if (!token) {
        throw new Error(messages.home.errors.sessionExpired);
      }
      const result = await downloadMarkers(token, projectId, videoId);
      if (!result.ok) {
        throw result.status === 402
          ? new ApiQueryError(result.message, 402)
          : new Error(text.markersError);
      }
      const url = URL.createObjectURL(result.data);
      const link = document.createElement("a");
      link.href = url;
      link.download = `preflight-markers-${projectId}.csv`;
      link.click();
      URL.revokeObjectURL(url);
    },
  });

  return (
    <div>
      <div className="flex flex-wrap items-center gap-x-1 gap-y-2">
        <Button variant="ai" size="sm" className="mr-1" onClick={onOpenCoach}>
          <Sparkles className="text-primary h-4 w-4" aria-hidden="true" />
          {text.openCoach}
        </Button>
        {children}
        {canCompare ? (
          <Button
            variant="ghost"
            size="sm"
            className="px-2.5"
            aria-expanded={compareOpen}
            onClick={onToggleCompare}
          >
            <GitCompare className="h-4 w-4" aria-hidden="true" />
            {compareOpen ? messages.compare.close : messages.compare.open}
          </Button>
        ) : null}
        <Button
          variant="ghost"
          size="sm"
          title={messages.share.open}
          className="px-2.5"
          onClick={onShare}
        >
          <Share2 className="h-4 w-4" aria-hidden="true" />
          {messages.share.openShort}
        </Button>
        <Button
          variant="ghost"
          size="sm"
          title={text.markers}
          className="px-2.5"
          disabled={markers.isPending}
          onClick={() => markers.mutate()}
        >
          <Download className="h-4 w-4" aria-hidden="true" />
          {text.markersShort}
        </Button>
      </div>
      {markers.isError ? (
        markers.error instanceof ApiQueryError ? (
          <PaywallMessage className="mt-2" message={markers.error.message} status={402} />
        ) : (
          <p role="alert" className="text-danger mt-2 text-xs">
            {markers.error.message}
          </p>
        )
      ) : null}
    </div>
  );
}
