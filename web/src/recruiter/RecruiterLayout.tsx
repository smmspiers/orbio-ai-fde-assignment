import { useState } from "react";
import { NavLink, Outlet, useOutletContext } from "react-router";

const NAME_KEY = "sazon.recruiterName";

type Context = { recruiter: string };

/** Who is acting, for the pages under the layout. Blank until they type their name. */
export function useRecruiter(): string {
  return useOutletContext<Context>().recruiter;
}

/**
 * The recruiter dashboard's frame. Recruiters don't sign in yet: the name they type is sent
 * as X-Recruiter and recorded with every decision and note.
 */
export function RecruiterLayout() {
  const [recruiter, setRecruiter] = useState(() => localStorage.getItem(NAME_KEY) ?? "");

  function rename(name: string) {
    setRecruiter(name);
    localStorage.setItem(NAME_KEY, name);
  }

  const tab = ({ isActive }: { isActive: boolean }) =>
    `rounded-md px-3 py-1.5 text-sm font-medium ${
      isActive ? "bg-white/20 text-white" : "text-white/80 hover:text-white"
    }`;

  return (
    <div className="min-h-dvh bg-stone-50">
      <header className="bg-emerald-700 text-white">
        <div className="mx-auto flex max-w-6xl flex-wrap items-center gap-4 px-6 py-3">
          <h1 className="font-semibold">Grupo Sazón · Recruiting</h1>
          <nav className="flex gap-1">
            <NavLink to="/recruiter" end className={tab}>
              Candidates
            </NavLink>
            <NavLink to="/recruiter/analytics" className={tab}>
              Analytics
            </NavLink>
          </nav>
          <label className="ml-auto flex items-center gap-2 text-sm text-white/80">
            Acting as
            <input
              value={recruiter}
              onChange={(e) => rename(e.target.value)}
              placeholder="Your name"
              className="w-40 rounded-md bg-white/15 px-2 py-1 text-white placeholder:text-white/60"
            />
          </label>
        </div>
      </header>
      <main className="mx-auto max-w-6xl px-6 py-6">
        <Outlet context={{ recruiter: recruiter.trim() } satisfies Context} />
      </main>
    </div>
  );
}

/** A white panel with an optional heading. */
export function Panel({
  title,
  children,
  className = "",
}: {
  title?: string;
  children: React.ReactNode;
  className?: string;
}) {
  return (
    <section className={`rounded-lg border border-gray-200 bg-white p-4 ${className}`}>
      {title && <h2 className="mb-3 text-sm font-semibold text-gray-900">{title}</h2>}
      {children}
    </section>
  );
}
