import type { Language } from "../api/generated.ts";

/** The page's own words, in the conversation's language (the agent's words come from the API). */
export const STRINGS = {
  es: {
    title: "Sofía · Grupo Sazón",
    subtitle: "Asistente automática de reclutamiento",
    starting: "Abriendo el chat…",
    loading: "Cargando la conversación…",
    placeholder: "Escribe un mensaje",
    send: "Enviar",
    typing: "Sofía está escribiendo…",
    failed: "No se pudo enviar el mensaje.",
    retry: "Reintentar",
    ended: "Esta conversación ha terminado. ¡Gracias!",
    unavailable: "El chat no está disponible ahora mismo. Inténtalo más tarde.",
    notFound: "No encontramos esta conversación.",
    startAgain: "Empezar de nuevo",
    newApplication: "Empezar otra solicitud",
    erase: "Borrar mis datos",
    eraseConfirm:
      "¿Borrar tus datos? Se cerrará la conversación y eliminaremos tus respuestas. No se puede deshacer.",
    erased: "Tus datos se han borrado. Puedes cerrar esta página.",
  },
  en: {
    title: "Sofía · Grupo Sazón",
    subtitle: "Automated recruiting assistant",
    starting: "Opening the chat…",
    loading: "Loading the conversation…",
    placeholder: "Type a message",
    send: "Send",
    typing: "Sofía is typing…",
    failed: "Your message couldn't be sent.",
    retry: "Retry",
    ended: "This conversation has ended. Thank you!",
    unavailable: "The chat isn't available right now. Please try again later.",
    notFound: "We couldn't find this conversation.",
    startAgain: "Start again",
    newApplication: "Start another application",
    erase: "Delete my data",
    eraseConfirm:
      "Delete your data? The conversation will end and your answers will be removed. This can't be undone.",
    erased: "Your data has been deleted. You can close this page.",
  },
} as const satisfies Record<Language, Record<string, string>>;

export type Strings = (typeof STRINGS)[Language];
