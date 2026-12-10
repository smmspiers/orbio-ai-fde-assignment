import { Link, Route, Routes } from "react-router";
import { AnalyticsPage } from "./recruiter/AnalyticsPage.tsx";
import { CandidatePage } from "./recruiter/CandidatePage.tsx";
import { CandidatesPage } from "./recruiter/CandidatesPage.tsx";
import { RecruiterLayout } from "./recruiter/RecruiterLayout.tsx";
import { ApplyPage } from "./routes/ApplyPage.tsx";
import { ChatPage } from "./routes/ChatPage.tsx";

export function App() {
  return (
    <Routes>
      <Route path="/" element={<Home />} />
      <Route path="/apply" element={<ApplyPage />} />
      <Route path="/apply/:screeningId" element={<ChatPage />} />
      <Route path="/recruiter" element={<RecruiterLayout />}>
        <Route index element={<CandidatesPage />} />
        <Route path="candidates/:candidateId" element={<CandidatePage />} />
        <Route path="analytics" element={<AnalyticsPage />} />
      </Route>
    </Routes>
  );
}

function Home() {
  return (
    <main className="mx-auto flex max-w-md flex-col gap-4 p-6">
      <h1 className="text-2xl font-semibold">Grupo Sazón · Screening</h1>
      <Link className="underline" to="/apply">
        Candidate chat
      </Link>
      <Link className="underline" to="/recruiter">
        Recruiter dashboard
      </Link>
    </main>
  );
}
