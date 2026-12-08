"use client";

import { zodResolver } from "@hookform/resolvers/zod";
import { LoaderCircle } from "lucide-react";
import { useRouter } from "next/navigation";
import { useState } from "react";
import { useForm, useWatch } from "react-hook-form";
import { z } from "zod";

import { Turnstile, turnstileSiteKey } from "@/components/auth/turnstile";
import { GoogleIcon } from "@/components/google-icon";
import { TermsText } from "@/components/terms-text";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { PasswordInput } from "@/components/ui/password-input";
import { PasswordStrengthHint } from "@/components/ui/password-strength";
import { acceptConsent } from "@/lib/api-client";
import { getMessages } from "@/lib/i18n";
import { createClient } from "@/lib/supabase/client";

const messages = getMessages();
const text = messages.auth;

// Тексты ошибок — функциями: язык можно сменить без перезагрузки страницы.
const emailField = z
  .string()
  .trim()
  .email({ error: () => text.errors.emailInvalid });
const passwordField = z.string().min(8, { error: () => text.errors.passwordTooShort });

const signInSchema = z.object({ email: emailField, password: passwordField });
const signUpSchema = signInSchema.extend({
  // Галочка обязательна: без согласия аккаунт не создаётся.
  terms: z.literal(true, { error: () => text.errors.termsRequired }),
});
const resetSchema = z.object({ email: emailField });

type Mode = "signIn" | "signUp" | "reset";
type FormValues = { email: string; password: string; terms: boolean };

/** Переводит код ошибки Supabase Auth в понятный русский текст. */
function describeAuthError(code: string | undefined): string {
  const errors = text.errors;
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
    case "captcha_failed":
      return errors.captchaFailed;
    default:
      return errors.generic;
  }
}

/** Ссылка после письма: обмен кода на сессию, затем — указанная страница. */
function callbackUrl(next?: string): string {
  const url = new URL("/auth/callback", window.location.origin);
  if (next) url.searchParams.set("next", next);
  return url.toString();
}

/** initialMode — «Попробовать бесплатно» с лендинга открывает сразу регистрацию (?mode=signup). */
export function LoginForm({
  callbackFailed,
  initialMode = "signIn",
}: {
  callbackFailed: boolean;
  initialMode?: "signIn" | "signUp";
}) {
  const router = useRouter();
  const [mode, setMode] = useState<Mode>(initialMode);
  const [formError, setFormError] = useState<string | null>(
    callbackFailed ? text.errors.callbackFailed : null,
  );
  const [notice, setNotice] = useState<string | null>(null);
  const [googlePending, setGooglePending] = useState(false);
  // Проверка «не робот» (Turnstile): без ключа сайта выключена.
  const [siteKey] = useState(turnstileSiteKey);
  const [captchaToken, setCaptchaToken] = useState<string | null>(null);
  const [captchaRound, setCaptchaRound] = useState(0);
  const schema = mode === "signUp" ? signUpSchema : mode === "reset" ? resetSchema : signInSchema;
  const {
    register,
    handleSubmit,
    clearErrors,
    control,
    formState: { errors, isSubmitting },
  } = useForm<FormValues>({
    resolver: zodResolver(schema as unknown as z.ZodType<FormValues, FormValues>),
    defaultValues: { email: "", password: "", terms: false },
  });

  const password = useWatch({ control, name: "password" });

  async function onSubmit(values: FormValues) {
    setFormError(null);
    setNotice(null);
    if (siteKey && !captchaToken) {
      setFormError(text.errors.captchaRequired);
      return;
    }
    // Токен одноразовый: после попытки (успешной или нет) виджет выдаёт новый.
    const token = captchaToken ?? undefined;
    if (siteKey) {
      setCaptchaToken(null);
      setCaptchaRound((value) => value + 1);
    }
    try {
      const supabase = createClient();
      if (mode === "reset") {
        const { error } = await supabase.auth.resetPasswordForEmail(values.email.trim(), {
          redirectTo: callbackUrl("/auth/reset"),
          captchaToken: token,
        });
        if (error) {
          setFormError(describeAuthError(error.code));
          return;
        }
        // Одинаковый ответ для существующей и несуществующей почты.
        setNotice(text.resetSent);
        return;
      }
      if (mode === "signIn") {
        const { error } = await supabase.auth.signInWithPassword({
          email: values.email.trim(),
          password: values.password,
          options: { captchaToken: token },
        });
        if (error) {
          setFormError(describeAuthError(error.code));
          return;
        }
      } else {
        const { data, error } = await supabase.auth.signUp({
          email: values.email.trim(),
          password: values.password,
          options: {
            emailRedirectTo: callbackUrl(),
            captchaToken: token,
            // Согласие отмечено до создания аккаунта; в профиль оно попадёт ниже или на
            // первом шаге онбординга (если подтверждение почты включено и сессии ещё нет).
            data: { terms_accepted: true },
          },
        });
        if (error) {
          setFormError(describeAuthError(error.code));
          return;
        }
        if (!data.session) {
          // Включено подтверждение почты: сессии нет, пока пользователь не перейдёт по ссылке.
          setNotice(text.checkEmail);
          return;
        }
        // Ошибка записи согласия не мешает: онбординг спросит его ещё раз.
        await acceptConsent(data.session.access_token).catch(() => undefined);
      }
      router.replace("/home");
      router.refresh();
    } catch {
      setFormError(text.errors.generic);
    }
  }

  async function signInWithGoogle() {
    setFormError(null);
    setGooglePending(true);
    const { error } = await createClient().auth.signInWithOAuth({
      provider: "google",
      options: { redirectTo: callbackUrl() },
    });
    if (error) {
      setGooglePending(false);
      setFormError(text.errors.googleFailed);
    }
  }

  function switchMode(next: Mode) {
    setMode(next);
    setFormError(null);
    setNotice(null);
    clearErrors();
  }

  const title =
    mode === "signIn" ? text.signInTitle : mode === "signUp" ? text.signUpTitle : text.resetTitle;
  const submit = mode === "signIn" ? text.signIn : mode === "signUp" ? text.signUp : text.resetSend;

  return (
    <section className="surface animate-rise-in w-full max-w-sm p-8">
      <h1 className="text-2xl font-semibold tracking-tight">{title}</h1>
      <p className="text-muted-foreground mt-2 text-sm">
        {mode === "reset" ? text.resetSubtitle : text.subtitle}
      </p>

      {mode === "reset" ? null : (
        <>
          <Button
            variant="secondary"
            className="mt-6 w-full"
            disabled={googlePending}
            onClick={() => void signInWithGoogle()}
          >
            {googlePending ? (
              <LoaderCircle className="h-4 w-4 animate-spin" aria-hidden="true" />
            ) : (
              <GoogleIcon />
            )}
            {text.google}
          </Button>
          <p className="text-muted-foreground mt-4 flex items-center gap-3 text-xs">
            <span className="bg-border h-px flex-1" aria-hidden="true" />
            {text.or}
            <span className="bg-border h-px flex-1" aria-hidden="true" />
          </p>
        </>
      )}

      <form
        onSubmit={handleSubmit(onSubmit)}
        noValidate
        className={mode === "reset" ? "mt-6 flex flex-col gap-4" : "mt-4 flex flex-col gap-4"}
      >
        <div className="flex flex-col gap-1.5">
          <label htmlFor="email" className="text-sm font-medium">
            {text.email}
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

        {mode === "reset" ? null : (
          <div className="flex flex-col gap-1.5">
            <div className="flex items-baseline justify-between gap-3">
              <label htmlFor="password" className="text-sm font-medium">
                {text.password}
              </label>
              {mode === "signIn" ? (
                <button
                  type="button"
                  onClick={() => switchMode("reset")}
                  className="text-primary focus-visible:ring-ring -my-3 cursor-pointer rounded py-3 text-xs underline-offset-2 hover:underline focus-visible:ring-2 focus-visible:outline-none"
                >
                  {text.forgot}
                </button>
              ) : null}
            </div>
            <PasswordInput
              id="password"
              autoComplete={mode === "signIn" ? "current-password" : "new-password"}
              aria-invalid={errors.password ? true : undefined}
              aria-describedby={errors.password ? "password-error" : undefined}
              {...register("password")}
            />
            {errors.password ? (
              <p id="password-error" className="text-danger text-xs">
                {errors.password.message}
              </p>
            ) : null}
            {mode === "signUp" ? <PasswordStrengthHint password={password} /> : null}
          </div>
        )}

        {mode === "signUp" ? (
          <div className="flex flex-col gap-1.5">
            <label className="flex cursor-pointer items-start gap-2 text-sm">
              <input
                type="checkbox"
                className="accent-primary mt-0.5 h-4 w-4 shrink-0 cursor-pointer"
                aria-invalid={errors.terms ? true : undefined}
                aria-describedby={errors.terms ? "terms-error" : undefined}
                {...register("terms")}
              />
              <TermsText />
            </label>
            {errors.terms ? (
              <p id="terms-error" className="text-danger text-xs">
                {errors.terms.message}
              </p>
            ) : null}
          </div>
        ) : null}

        {siteKey ? (
          <Turnstile siteKey={siteKey} onToken={setCaptchaToken} round={captchaRound} />
        ) : null}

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
          {submit}
        </Button>
      </form>

      <button
        type="button"
        onClick={() => switchMode(mode === "signIn" ? "signUp" : "signIn")}
        className="text-muted-foreground hover:text-foreground focus-visible:ring-ring mt-2 min-h-11 w-full cursor-pointer rounded-md text-center text-sm transition duration-200 focus-visible:ring-2 focus-visible:outline-none"
      >
        {mode === "signIn" ? text.switchToSignUp : text.switchToSignIn}
      </button>
    </section>
  );
}
