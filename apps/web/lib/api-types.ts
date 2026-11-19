/** Типы API из схемы OpenAPI бэкенда (packages/shared, команда `npm run generate:api`). */
import type { components } from "@shared/api";

type Schemas = components["schemas"];

export type Me = Schemas["MeResponse"];
export type PlanName = Me["plan"];
export type UploadLimits = Me["upload_limits"];
export type Project = Schemas["ProjectOut"];
export type ProjectList = Schemas["ProjectListResponse"];
export type CreateProjectRequest = Schemas["CreateProjectRequest"];
export type ProjectOptions = NonNullable<CreateProjectRequest["options"]>;
export type UploadMode = CreateProjectRequest["mode"];
export type SignUploadRequest = Schemas["SignUploadRequest"];
export type SignUploadResponse = Schemas["SignUploadResponse"];
export type ProjectStatus = Schemas["ProjectStatusOut"];
export type Job = Schemas["JobOut"];
export type JobStep = Job["step"];
export type ReportResponse = Schemas["ReportOut"];
export type ReviewReport = ReportResponse["report"];
export type CriterionReport = Schemas["CriterionReport"];
export type AdviceItem = Schemas["AdviceItem"];
export type MainWeakness = Schemas["MainWeakness"];
export type Playback = Schemas["PlaybackOut"];
export type ChatRequest = Schemas["ChatRequest"];
export type ChatMessage = Schemas["ChatMessageOut"];
export type Conversation = Schemas["ConversationOut"];
export type CoachUsage = Schemas["CoachUsage"];
export type QuickAction = NonNullable<ChatRequest["quick_action"]>;
export type ActionResult = Schemas["ActionResultOut"];
