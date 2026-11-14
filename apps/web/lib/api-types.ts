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
