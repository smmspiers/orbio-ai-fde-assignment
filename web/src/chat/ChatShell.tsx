import type { ReactNode } from "react";
import type { Strings } from "./strings.ts";

/** Phone-shaped frame: header, then the page's content filling the rest of the screen. */
export function ChatShell({
  strings,
  action,
  children,
}: {
  strings: Strings;
  action?: ReactNode;
  children: ReactNode;
}) {
  return (
    <div className="mx-auto flex h-dvh max-w-md flex-col bg-stone-100 sm:border-x sm:border-gray-200">
      <header className="flex items-center gap-3 bg-emerald-700 px-4 py-3 text-white">
        <div
          aria-hidden
          className="flex size-9 items-center justify-center rounded-full bg-white/20 font-semibold"
        >
          S
        </div>
        <div className="flex-1">
          <h1 className="leading-tight font-semibold">{strings.title}</h1>
          <p className="text-xs text-white/80">{strings.subtitle}</p>
        </div>
        {action}
      </header>
      {children}
    </div>
  );
}

export function Notice({ children }: { children: ReactNode }) {
  return (
    <div className="flex flex-1 flex-col items-center justify-center gap-4 p-6 text-center text-gray-600">
      {children}
    </div>
  );
}
