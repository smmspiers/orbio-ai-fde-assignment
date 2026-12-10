import { useEffect, useRef, useState } from "react";
import { Navigate, useSearchParams } from "react-router";
import { startScreening } from "../api/generated.ts";
import { ChatShell, Notice } from "../chat/ChatShell.tsx";
import { guessCountry, guessLanguage, thisDevice } from "../chat/locale.ts";
import { rememberedScreening } from "../chat/storage.ts";
import { STRINGS } from "../chat/strings.ts";

/**
 * Where a job ad links to (/apply, or /apply?lang=en&country=MX): resumes this device's
 * screening, or starts one and moves to its chat. Without those, the language and country are
 * guessed from the browser.
 */
export function ApplyPage() {
  const [params] = useSearchParams();
  const [{ language, country }] = useState(() => {
    const device = thisDevice();
    const country = guessCountry(params, device);
    return { language: guessLanguage(params, device, country), country };
  });
  const strings = STRINGS[language];
  const [screeningId, setScreeningId] = useState(rememberedScreening.get);
  const [failed, setFailed] = useState(false);
  const started = useRef(false); // StrictMode runs effects twice: start one screening, not two

  useEffect(() => {
    if (screeningId || started.current) return;
    started.current = true;
    startScreening({ language, ...(country && { country }) })
      .then((response) => {
        if (response.status !== 201) throw new Error(`status ${response.status}`);
        rememberedScreening.set(response.data.screeningId);
        setScreeningId(response.data.screeningId);
      })
      .catch(() => setFailed(true));
  }, [screeningId, language, country]);

  // The link's ?country= goes along, so "Start again" in the chat starts in the same country.
  const linked = params.get("country");
  if (screeningId) {
    const query = linked ? `?${new URLSearchParams({ country: linked })}` : "";
    return <Navigate to={`/apply/${screeningId}${query}`} replace />;
  }
  return (
    <ChatShell strings={strings}>
      <Notice>{failed ? strings.unavailable : strings.starting}</Notice>
    </ChatShell>
  );
}
