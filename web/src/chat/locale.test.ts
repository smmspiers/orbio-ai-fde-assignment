import { expect, test } from "vitest";
import { type Device, guessCountry, guessLanguage } from "./locale.ts";

const params = (query = "") => new URLSearchParams(query);
const device = (languages: string[], timeZone?: string): Device => ({ languages, timeZone });

test("the apply link's language wins, then Spanish for a known country, then the browser's", () => {
  expect(guessLanguage(params("lang=en"), device(["es-MX"]), "MX")).toBe("en");
  expect(guessLanguage(params(), device(["en-GB"]), "MX")).toBe("es"); // a job in Mexico
  expect(guessLanguage(params(), device(["en-GB", "es"]), null)).toBe("en");
  expect(guessLanguage(params(), device(["fr-FR", "es-ES"]), null)).toBe("es");
  expect(guessLanguage(params(), device(["fr-FR"]), null)).toBe("es");
});

test("the country is independent of the language: an English browser in Mexico is Mexico", () => {
  expect(guessCountry(params(), device(["en-US"], "America/Mexico_City"))).toBe("MX");
  expect(guessCountry(params(), device(["es-MX"], "Europe/Madrid"))).toBe("ES"); // where they are
  expect(guessCountry(params(), device(["en-GB"], "Atlantic/Canary"))).toBe("ES");
});

test("the link's country wins; the language's region is the last resort", () => {
  expect(guessCountry(params("country=mx"), device(["es-ES"], "Europe/Madrid"))).toBe("MX");
  expect(guessCountry(params(), device(["es-MX"], "UTC"))).toBe("MX");
  expect(guessCountry(params(), device(["en-GB"], "Europe/London"))).toBeNull();
});
