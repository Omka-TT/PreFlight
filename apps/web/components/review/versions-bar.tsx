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

interface VersionsBarProps {
  projectId: string;
  versions: Version[];
  selectedVideoId: string | null;
  canUpload: boolean;
  onSelect: (videoId: string | null) => void;
}

/** Переключатель версий и загрузка исправленной версии (та же подписанная ссылка, что и на Home). */
export function VersionsBar({
  projectId,
  versions,
  selectedVideoId,
  canUpload,
  onSelect,
}: VersionsBarProps) {
  const queryClient = useQueryClient();
  const inputRef = useRef<HTMLInputElement>(null);
  const [phase, setPhase] = useState<Phase>({ kind: "idle" });
  const latest = versions.at(-1);
  const selected = versions.find((item) => item.video_id === selectedVideoId) ?? latest;
  const busy = phase.kind === "uploading" || phase.kind === "registering";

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
    onSelect(null);
    setPhase({ kind: "done", number: created.data.items.at(-1)?.version_number ?? 0 });
  }

  return (
    <section className="rounded-card border-border bg-card flex flex-wrap items-center gap-3 border p-4">
      {versions.length > 1 ? (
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
      ) : null}
      <input
        ref={inputRef}
        type="file"
        accept="video/mp4,video/quicktime,.mp4,.mov"
        className="sr-only"
        tabIndex={-1}
        onChange={(event) => void onFile(event)}
      />
      <Button
        variant="secondary"
        size="sm"
        disabled={!canUpload || busy}
        title={canUpload ? undefined : text.busy}
        onClick={() => inputRef.current?.click()}
      >
        {busy ? (
          <LoaderCircle className="h-4 w-4 animate-spin" aria-hidden="true" />
        ) : (
          <Upload className="h-4 w-4" aria-hidden="true" />
        )}
        {text.upload}
      </Button>
      <p role="status" className="text-muted-foreground text-xs">
        {phase.kind === "uploading"
          ? formatMessage(text.uploading, { percent: phase.percent })
          : phase.kind === "registering"
            ? text.registering
            : phase.kind === "done"
              ? formatMessage(text.uploaded, { number: phase.number })
              : null}
      </p>
      {phase.kind === "error" ? (
        <p role="alert" className="text-danger w-full text-xs">
          {text.uploadError}: {phase.message}
        </p>
      ) : null}
      {selected && latest && selected.video_id !== latest.video_id ? (
        <p className="text-warning flex w-full flex-wrap items-center gap-2 text-xs">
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
    </section>
  );
}
