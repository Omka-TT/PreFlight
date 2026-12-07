"use client";

import { zodResolver } from "@hookform/resolvers/zod";
import { LoaderCircle } from "lucide-react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useState } from "react";
import { useForm, useWatch } from "react-hook-form";
import { z } from "zod";

import { Button } from "@/components/ui/button";
import { PasswordInput } from "@/components/ui/password-input";
import { PasswordStrengthHint } from "@/components/ui/password-strength";
import { getMessages } from "@/lib/i18n";
import { createClient } from "@/lib/supabase/client";

const text = getMessages().auth;

const schema = z
  .object({
    password: z.string().min(8, { error: () => text.errors.passwordTooShort }),
    repeat: z.string(),
  })
  .refine((values) => values.password === values.repeat, {
    path: ["repeat"],
    error: () => text.errors.passwordsDiffer,
  });

type Values = z.infer<typeof schema>;

export function ResetForm() {
  const router = useRouter();
  const [formError, setFormError] = useState<string | null>(null);
  const {
    register,
    handleSubmit,
    control,
    formState: { errors, isSubmitting },
  } = useForm<Values>({
    resolver: zodResolver(schema),
    defaultValues: { password: "", repeat: "" },
  });

  const password = useWatch({ control, name: "password" });

  async function onSubmit(values: Values) {
    setFormError(null);
    const supabase = createClient();
    const { data } = await supabase.auth.getSession();
    if (!data.session) {
      // Ссылка устарела или открыта в другом браузере: сессии сброса нет.
      setFormError(text.errors.resetExpired);
      return;
    }
    const { error } = await supabase.auth.updateUser({ password: values.password });
    if (error) {
      setFormError(error.code === "same_password" ? text.errors.samePassword : text.errors.generic);
      return;
    }
    router.replace("/home");
    router.refresh();
  }

  return (
    <section className="surface animate-rise-in w-full max-w-sm p-8">
      <h1 className="text-2xl font-semibold tracking-tight">{text.newPasswordTitle}</h1>
      <form onSubmit={handleSubmit(onSubmit)} noValidate className="mt-6 flex flex-col gap-4">
        <div className="flex flex-col gap-1.5">
          <label htmlFor="password" className="text-sm font-medium">
            {text.newPassword}
          </label>
          <PasswordInput
            id="password"
            autoComplete="new-password"
            aria-invalid={errors.password ? true : undefined}
            aria-describedby={errors.password ? "password-error" : undefined}
            {...register("password")}
          />
          {errors.password ? (
            <p id="password-error" className="text-danger text-xs">
              {errors.password.message}
            </p>
          ) : null}
          <PasswordStrengthHint password={password} />
        </div>
        <div className="flex flex-col gap-1.5">
          <label htmlFor="repeat" className="text-sm font-medium">
            {text.repeatPassword}
          </label>
          <PasswordInput
            id="repeat"
            autoComplete="new-password"
            aria-invalid={errors.repeat ? true : undefined}
            aria-describedby={errors.repeat ? "repeat-error" : undefined}
            {...register("repeat")}
          />
          {errors.repeat ? (
            <p id="repeat-error" className="text-danger text-xs">
              {errors.repeat.message}
            </p>
          ) : null}
        </div>
        {formError ? (
          <p role="alert" className="text-danger text-sm">
            {formError}{" "}
            <Link href="/login" className="text-primary underline-offset-2 hover:underline">
              {text.backToLogin}
            </Link>
          </p>
        ) : null}
        <Button type="submit" disabled={isSubmitting}>
          {isSubmitting ? (
            <LoaderCircle className="h-4 w-4 animate-spin" aria-hidden="true" />
          ) : null}
          {text.savePassword}
        </Button>
      </form>
    </section>
  );
}
