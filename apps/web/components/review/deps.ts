import { getPlayback, getProjectStatus, getReport } from "@/lib/api-client";
import type { ReviewQueryDeps } from "@/lib/review-query";
import { getBrowserAccessToken } from "@/lib/supabase/token";

export const browserReviewDeps: ReviewQueryDeps = {
  getAccessToken: getBrowserAccessToken,
  fetchStatus: getProjectStatus,
  fetchReport: getReport,
  fetchPlayback: getPlayback,
};
