import { Link, Route, Routes } from "react-router";
import { ApplyPage } from "./routes/ApplyPage.tsx";
import { ChatPage } from "./routes/ChatPage.tsx";
import { RecruiterPage } from "./routes/RecruiterPage.tsx";

export function App() {
  return (
    <Routes>
      <Route path="/" element={<Home />} />
      <Route path="/apply" element={<ApplyPage />} />
      <Route path="/apply/:screeningId" element={<ChatPage />} />
      <Route path="/recruiter" element={<RecruiterPage />} />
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
