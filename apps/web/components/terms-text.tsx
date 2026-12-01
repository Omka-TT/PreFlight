import Link from "next/link";

import { getMessages } from "@/lib/i18n";

const text = getMessages().auth;

/** «Я принимаю условия использования и политику конфиденциальности» со ссылками. */
export function TermsText() {
  return (
    <span>
      {text.termsBefore}
      <Link
        href="/legal/terms"
        target="_blank"
        className="text-primary touch-target relative underline-offset-2 hover:underline"
      >
        {text.termsLink}
      </Link>
      {text.termsMiddle}
      <Link
        href="/legal/privacy"
        target="_blank"
        className="text-primary touch-target relative underline-offset-2 hover:underline"
      >
        {text.privacyLink}
      </Link>
      {text.termsAfter}
    </span>
  );
}
