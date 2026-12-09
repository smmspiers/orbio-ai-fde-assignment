import { useEffect, useRef, useState } from "react";
import { Navigate, useSearchParams } from "react-router";
import { type Language, startScreening } from "../api/generated.ts";
import { ChatShell, Notice } from "../chat/ChatShell.tsx";
import { rememberedScreening } from "../chat/storage.ts";
import { STRINGS } from "../chat/strings.ts";

/**
 * Where a job ad links to (/apply, or /apply?lang=en): resumes this device's screening, or
 * starts one and moves to its chat.
 */
export function ApplyPage() {
  const [params] = useSearchParams();
  const language: Language = params.get("lang") === "en" ? "en" : "es";
  const strings = STRINGS[language];
  const [screeningId, setScreeningId] = useState(rememberedScreening.get);
  const [failed, setFailed] = useState(false);
  const started = useRef(false); // StrictMode runs effects twice: start one screening, not two

  useEffect(() => {
    if (screeningId || started.current) return;
    started.current = true;
    startScreening({ language })
      .then((response) => {
        if (response.status !== 201) throw new Error(`status ${response.status}`);
        rememberedScreening.set(response.data.screeningId);
        setScreeningId(response.data.screeningId);
      })
      .catch(() => setFailed(true));
  }, [screeningId, language]);

  if (screeningId) return <Navigate to={`/apply/${screeningId}`} replace />;
  return (
    <ChatShell strings={strings}>
      <Notice>{failed ? strings.unavailable : strings.starting}</Notice>
    </ChatShell>
  );
}
