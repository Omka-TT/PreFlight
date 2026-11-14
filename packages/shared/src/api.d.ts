/**
 * ВРЕМЕННЫЙ файл: написан вручную по схемам бэкенда, пока генератор не запускался.
 * Команда `npm run generate:api` заменит его файлом, сгенерированным openapi-typescript.
 * Не редактировать вручную.
 */

export interface components {
  schemas: {
    UsageOut: {
      period: string;
      minutes_used: number;
      minutes_limit: number;
    };
    UploadLimitsOut: {
      review_max_file_mb: number;
      clipping_max_file_mb: number;
      allowed_content_types: string[];
    };
    MeResponse: {
      id: string;
      email: string | null;
      plan: "free" | "starter" | "pro";
      onboarding_completed: boolean;
      usage: components["schemas"]["UsageOut"];
      upload_limits: components["schemas"]["UploadLimitsOut"];
    };
    ProjectOut: {
      id: string;
      mode: "review" | "clipping";
      source_type: "upload" | "youtube";
      source_url: string | null;
      title: string;
      status: string;
      duration: number | null;
      created_at: string;
    };
    ProjectListResponse: {
      items: components["schemas"]["ProjectOut"][];
    };
    ProjectOptions: {
      language?: "auto" | "ru" | "en" | "es" | "de" | "fr" | "it" | "pt" | "tr" | "uk" | "kk";
      clip_length?: "auto" | "lt30" | "30_60" | "60_90";
      topic_hint?: string | null;
      range_start_sec?: number | null;
      range_end_sec?: number | null;
    };
    UploadSource: {
      type: "upload";
      upload_id: string;
      filename: string;
    };
    YoutubeSource: {
      type: "youtube";
      url: string;
      rights_confirmed: boolean;
    };
    CreateProjectRequest: {
      mode: "review" | "clipping";
      title?: string | null;
      options?: components["schemas"]["ProjectOptions"];
      source: components["schemas"]["UploadSource"] | components["schemas"]["YoutubeSource"];
    };
    SignUploadRequest: {
      mode: "review" | "clipping";
      filename: string;
      size_bytes: number;
      content_type: string;
    };
    SignUploadResponse: {
      upload_id: string;
      upload_url: string;
      max_size_bytes: number;
    };
  };
}
