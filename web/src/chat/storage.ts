/** The applicant's screening on this device, so reopening /apply resumes it. */
const KEY = "sazon.screeningId";

export const rememberedScreening = {
  get: (): string | null => localStorage.getItem(KEY),
  set: (screeningId: string) => localStorage.setItem(KEY, screeningId),
  forget: () => localStorage.removeItem(KEY),
};
