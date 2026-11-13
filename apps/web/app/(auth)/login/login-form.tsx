"use client";

import { zodResolver } from "@hookform/resolvers/zod";
import { LoaderCircle } from "lucide-react";
import { useRouter } from "next/navigation";
import { useState } from "react";
import { useForm } from "react-hook-form";
import { z } from "zod";

import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { getMessages } from "@/lib/i18n";
import { createClient } from "@/lib/supabase/client";

const messages = getMessages();

const formSchema = z.object({
  email: z.string().trim().email(messages.auth.errors.emailInvalid),
  password: z.string().min(8, messages.auth.errors.passwordTooShort),
});

type FormValues = z.infer<typeof formSchema>;
type Mode = "signIn" | "signUp";

/** Переводит код ошибки Supabase Auth в понятный русский текст. */
function describeAuthError(code: string | undefined): string {
  const errors = messages.auth.errors;
  switch (code) {
    case "invalid_credentials":
      return errors.invalidCredentials;
    case "email_not_confirmed":
      return errors.emailNotConfirmed;
    case "user_already_exists":
    case "email_exists":
      return errors.userExists;
    case "over_request_rate_limit":
    case "over_email_send_rate_limit":
      return errors.rateLimited;
    case "weak_password":
      return errors.passwordTooShort;
    default:
      return errors.generic;
  }
}

export function LoginForm({ callbackFailed }: { callbackFailed: boolean }) {
  const router = useRouter();
  const [mode, setMode] = useState<Mode>("signIn");
  const [formError, setFormError] = useState<string | null>(
    callbackFailed ? messages.auth.errors.callbackFailed : null,
  );
  const [notice, setNotice] = useState<string | null>(null);
  const {
    register,
    handleSubmit,
    formState: { errors, isSubmitting },
  } = useForm<FormValues>({
    resolver: zodResolver(formSchema),
    defaultValues: { email: "", password: "" },
  });

  async function onSubmit(values: FormValues) {
    setFormError(null);
    setNotice(null);
    try {
      const supabase = createClient();
      if (mode === "signIn") {
        const { error } = await supabase.auth.signInWithPassword(values);
        if (error) {
          setFormError(describeAuthError(error.code));
          return;
        }
      } else {
        const { data, error } = await supabase.auth.signUp({
          ...values,
          options: { emailRedirectTo: `${window.location.origin}/auth/callback` },
        });
        if (error) {
          setFormError(describeAuthError(error.code));
          return;
        }
        if (!data.session) {
          // Включено подтверждение почты: сессии нет, пока пользователь не перейдёт по ссылке.
          setNotice(messages.auth.checkEmail);
          return;
        }
      }
      router.replace("/home");
      router.refresh();
    } catch {
      setFormError(messages.auth.errors.generic);
    }
  }

  function switchMode() {
    setMode((current) => (current === "signIn" ? "signUp" : "signIn"));
    setFormError(null);
    setNotice(null);
  }

  const isSignIn = mode === "signIn";

  return (
    <section className="rounded-card border-border bg-card w-full max-w-sm border p-8 shadow-sm">
      <h1 className="text-2xl font-semibold tracking-tight">
        {isSignIn ? messages.auth.signInTitle : messages.auth.signUpTitle}
      </h1>
      <p className="text-muted-foreground mt-2 text-sm">{messages.auth.subtitle}</p>

      <form onSubmit={handleSubmit(onSubmit)} noValidate className="mt-6 flex flex-col gap-4">
        <div className="flex flex-col gap-1.5">
          <label htmlFor="email" className="text-sm font-medium">
            {messages.auth.email}
          </label>
          <Input
            id="email"
            type="email"
            autoComplete="email"
            aria-invalid={errors.email ? true : undefined}
            aria-describedby={errors.email ? "email-error" : undefined}
            {...register("email")}
          />
          {errors.email ? (
            <p id="email-error" className="text-danger text-xs">
              {errors.email.message}
            </p>
          ) : null}
        </div>

        <div className="flex flex-col gap-1.5">
          <label htmlFor="password" className="text-sm font-medium">
            {messages.auth.password}
          </label>
          <Input
            id="password"
            type="password"
            autoComplete={isSignIn ? "current-password" : "new-password"}
            aria-invalid={errors.password ? true : undefined}
            aria-describedby={errors.password ? "password-error" : undefined}
            {...register("password")}
          />
          {errors.password ? (
            <p id="password-error" className="text-danger text-xs">
              {errors.password.message}
            </p>
          ) : null}
        </div>

        {formError ? (
          <p role="alert" className="text-danger text-sm">
            {formError}
          </p>
        ) : null}
        {notice ? (
          <p role="status" className="text-success text-sm">
            {notice}
          </p>
        ) : null}

        <Button type="submit" disabled={isSubmitting}>
          {isSubmitting ? (
            <LoaderCircle className="h-4 w-4 animate-spin" aria-hidden="true" />
          ) : null}
          {isSignIn ? messages.auth.signIn : messages.auth.signUp}
        </Button>
      </form>

      <button
        type="button"
        onClick={switchMode}
        className="text-muted-foreground hover:text-foreground focus-visible:ring-ring mt-4 w-full cursor-pointer rounded-md text-center text-sm transition duration-200 focus-visible:ring-2 focus-visible:outline-none"
      >
        {isSignIn ? messages.auth.switchToSignUp : messages.auth.switchToSignIn}
      </button>
    </section>
  );
}
