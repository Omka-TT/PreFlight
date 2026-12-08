import { LoginForm } from "./login-form";
import { Logo } from "@/components/logo";

export default async function LoginPage({
  searchParams,
}: {
  searchParams: Promise<{ error?: string; mode?: string }>;
}) {
  const { error, mode } = await searchParams;

  return (
    <main className="flex min-h-screen flex-col items-center justify-center gap-6 p-4">
      <Logo href="/" />
      <LoginForm
        callbackFailed={error === "callback"}
        initialMode={mode === "signup" ? "signUp" : "signIn"}
      />
    </main>
  );
}
