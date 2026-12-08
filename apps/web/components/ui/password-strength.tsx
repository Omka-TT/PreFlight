import { getMessages } from "@/lib/i18n";
import { passwordStrength } from "@/lib/password";
import { cn } from "@/lib/utils";

const text = getMessages().auth.strength;

const TONES = ["", "bg-danger", "bg-warning", "bg-success", "bg-success"] as const;
const LABEL_TONES = ["", "text-danger", "text-warning", "text-success", "text-success"] as const;

/** Полоска из четырёх делений, уровень словами и одна-две подсказки, что добавить. */
export function PasswordStrengthHint({ password, id }: { password: string; id?: string }) {
  const { level, missing } = passwordStrength(password);
  if (level === 0) return null;
  const hints = missing.slice(0, 2).map((hint) => text.hints[hint]);
  return (
    <div id={id} className="animate-fade-in" aria-live="polite">
      <div className="flex gap-1" aria-hidden="true">
        {[1, 2, 3, 4].map((step) => (
          <span key={step} className="bg-muted h-1 flex-1 overflow-hidden rounded-full">
            <span
              className={cn(
                "block h-full origin-left rounded-full transition-transform duration-200 ease-out",
                TONES[level],
                step <= level ? "scale-x-100" : "scale-x-0",
              )}
            />
          </span>
        ))}
      </div>
      <p className="mt-1.5 text-xs">
        <span className={cn("font-medium", LABEL_TONES[level])}>{text.levels[level - 1]}</span>
        {hints.length > 0 ? (
          <span className="text-muted-foreground"> · {hints.join(", ")}</span>
        ) : null}
      </p>
    </div>
  );
}
