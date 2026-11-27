"use client";

import { useQueryClient } from "@tanstack/react-query";
import { LoaderCircle, Upload } from "lucide-react";
import { useRef, useState, type ChangeEvent } from "react";

import { Button } from "@/components/ui/button";
import { createVersion, signUpload } from "@/lib/api-client";
import type { Version } from "@/lib/api-types";
import { sha256OfFile } from "@/lib/hash";
import { formatMessage, getMessages } from "@/lib/i18n";
import { PROJECT_STATUS_QUERY_KEY } from "@/lib/review-query";
import { getBrowserAccessToken } from "@/lib/supabase/token";
import { uploadFileToSignedUrl } from "@/lib/upload";

const messages = getMessages();
const text = messages.versions;

export const VERSIONS_QUERY_KEY = "versions";

type Phase =
  | { kind: "idle" }
  | { kind: "uploading"; percent: number }
  | { kind: "registering" }
  | { kind: "done"; number: number }
  | { kind: "error"; message: string };

export interface VersionUpload {
  phase: Phase;
  busy: boolean;
  onFile: (event: ChangeEvent<HTMLInputElement>) => Promise<void>;
}

/** Загрузка исправленной версии (та же подписанная ссылка, что и на Home). */
export function useVersionUpload(projectId: string, onUploaded: () => void): VersionUpload {
  const queryClient = useQueryClient();
  const [phase, setPhase] = useState<Phase>({ kind: "idle" });

  async function onFile(event: ChangeEvent<HTMLInputElement>) {
    const file = event.target.files?.[0];
    event.target.value = "";
    if (!file) return;
    const token = await getBrowserAccessToken();
    if (!token) {
      setPhase({ kind: "error", message: messages.home.errors.sessionExpired });
      return;
    }
    setPhase({ kind: "uploading", percent: 0 });
    const signed = await signUpload(token, {
      mode: "review",
      filename: file.name,
      size_bytes: file.size,
      content_type: file.type,
    });
    if (!signed.ok) {
      setPhase({ kind: "error", message: signed.message });
      return;
    }
    // Хеш считается параллельно с загрузкой; он нужен только для подсказки «бесплатно».
    const hashing = sha256OfFile(file);
    try {
      await uploadFileToSignedUrl(signed.data.upload_url, file, {
        onProgress: (percent) => setPhase({ kind: "uploading", percent }),
      });
    } catch {
      setPhase({ kind: "error", message: messages.home.errors.uploadFailed });
      return;
    }
    setPhase({ kind: "registering" });
    const created = await createVersion(token, projectId, {
      upload_id: signed.data.upload_id,
      filename: file.name,
      declared_sha256: await hashing,
    });
    if (!created.ok) {
      setPhase({ kind: "error", message: created.message });
      return;
    }
    void queryClient.invalidateQueries({ queryKey: [VERSIONS_QUERY_KEY, projectId] });
    void queryClient.invalidateQueries({ queryKey: [PROJECT_STATUS_QUERY_KEY, projectId] });
    onUploaded();
    setPhase({ kind: "done", number: created.data.items.at(-1)?.version_number ?? 0 });
  }

  return { phase, busy: phase.kind === "uploading" || phase.kind === "registering", onFile };
}

export function VersionUploadButton({ upload }: { upload: VersionUpload }) {
  const inputRef = useRef<HTMLInputElement>(null);
  return (
    <>
      <input
        ref={inputRef}
        type="file"
        accept="video/mp4,video/quicktime,.mp4,.mov"
        className="sr-only"
        tabIndex={-1}
        aria-hidden="true"
        onChange={(event) => void upload.onFile(event)}
      />
      <Button
        variant="secondary"
        size="sm"
        title={text.upload}
        disabled={upload.busy}
        onClick={() => inputRef.current?.click()}
      >
        {upload.busy ? (
          <LoaderCircle className="h-4 w-4 animate-spin" aria-hidden="true" />
        ) : (
          <Upload className="h-4 w-4" aria-hidden="true" />
        )}
        {text.uploadShort}
      </Button>
    </>
  );
}

export function VersionUploadStatus({ upload }: { upload: VersionUpload }) {
  const { phase } = upload;
  if (phase.kind === "idle") return null;
  if (phase.kind === "error") {
    return (
      <p role="alert" className="text-danger text-sm">
        {text.uploadError}: {phase.message}
      </p>
    );
  }
  return (
    <p role="status" className="text-muted-foreground text-sm">
      {phase.kind === "uploading"
        ? formatMessage(text.uploading, { percent: phase.percent })
        : phase.kind === "registering"
          ? text.registering
          : formatMessage(text.uploaded, { number: phase.number })}
    </p>
  );
}

interface VersionPickerProps {
  versions: Version[];
  selectedVideoId: string | null;
  onSelect: (videoId: string | null) => void;
}

/** Выбор версии; одна версия — выбирать нечего. */
export function VersionPicker({ versions, selectedVideoId, onSelect }: VersionPickerProps) {
  const latest = versions.at(-1);
  const selected = versions.find((item) => item.video_id === selectedVideoId) ?? latest;
  if (versions.length < 2) return null;
  return (
    <div className="flex flex-wrap items-center gap-x-4 gap-y-2">
      <label className="flex items-center gap-2 text-sm">
        <span className="text-muted-foreground">{text.label}</span>
        <select
          value={selected?.video_id ?? ""}
          onChange={(event) =>
            onSelect(event.target.value === latest?.video_id ? null : event.target.value)
          }
          className="rounded-control border-input bg-background h-9 border px-2 text-sm"
        >
          {versions.map((item) => (
            <option key={item.video_id} value={item.video_id}>
              {item.score === null
                ? formatMessage(text.optionUnchecked, { number: item.version_number })
                : formatMessage(text.optionScore, {
                    number: item.version_number,
                    score: item.score,
                  })}
            </option>
          ))}
        </select>
      </label>
      {selected && latest && selected.video_id !== latest.video_id ? (
        <p className="text-warning flex flex-wrap items-center gap-2 text-sm">
          {formatMessage(text.viewingOld, {
            number: selected.version_number,
            latest: latest.version_number,
          })}
          <button
            type="button"
            className="text-primary cursor-pointer underline-offset-2 hover:underline"
            onClick={() => onSelect(null)}
          >
            {text.showLatest}
          </button>
        </p>
      ) : null}
    </div>
  );
}
