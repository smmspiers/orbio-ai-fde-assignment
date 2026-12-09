import { useParams } from "react-router";

/** Candidate-facing, mobile-first chat. Placeholder until the chat endpoints exist. */
export function ApplyPage() {
  const { screeningId } = useParams();
  return (
    <main className="mx-auto max-w-md p-6">
      <h1 className="text-xl font-semibold">Solicitud · {screeningId}</h1>
      <p className="text-gray-600">Chat coming soon.</p>
    </main>
  );
}
