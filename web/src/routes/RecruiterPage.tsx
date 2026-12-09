import { useHealth } from "../api/generated.ts";

/** Recruiter dashboard. For now it only shows the API's health, proving the generated client works. */
export function RecruiterPage() {
  const health = useHealth();
  const apiStatus = health.data?.status === 200 ? health.data.data.status : "unreachable";
  return (
    <main className="mx-auto max-w-5xl p-6">
      <h1 className="text-xl font-semibold">Recruiter dashboard</h1>
      <p className="text-gray-600">API: {health.isPending ? "checking…" : apiStatus}</p>
    </main>
  );
}
