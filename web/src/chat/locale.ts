import type { Country, Language } from "../api/generated.ts";

/** Where the browser is, for a guess at the applicant's country and language. */
export type Device = { languages: readonly string[]; timeZone: string | undefined };

export function thisDevice(): Device {
  return {
    languages: navigator.languages?.length ? navigator.languages : [navigator.language],
    timeZone: Intl.DateTimeFormat().resolvedOptions().timeZone,
  };
}

const MEXICAN_ZONES =
  /^America\/(Mexico_City|Monterrey|Merida|Cancun|Tijuana|Chihuahua|Ciudad_Juarez|Hermosillo|Mazatlan|Matamoros|Ojinaga|Bahia_Banderas)$/;
const SPANISH_ZONES = /^(Europe\/Madrid|Atlantic\/Canary|Africa\/Ceuta)$/;

/** The language to greet in: the apply link's ?lang=; else Spanish when we know the country
 * (the job is in Spain or Mexico, whatever the browser says); else the browser's; else Spanish.
 * The conversation then follows whatever language the applicant writes or speaks. */
export function guessLanguage(
  params: URLSearchParams,
  device: Device,
  country: Country | null,
): Language {
  const asked = params.get("lang");
  if (asked === "es" || asked === "en") return asked;
  if (country !== null) return "es";
  for (const tag of device.languages) {
    const language = tag.toLowerCase().split("-")[0];
    if (language === "es" || language === "en") return language;
  }
  return "es";
}

/** Spain or Mexico, independent of the language: the link's ?country= (the ad knows where it
 * ran), else the time zone (where the device is), else the browser language's region. Only a
 * guess: the first question asks where they are, and their answer replaces it. */
export function guessCountry(params: URLSearchParams, device: Device): Country | null {
  const asked = params.get("country")?.toUpperCase();
  if (asked === "ES" || asked === "MX") return asked;
  if (device.timeZone && MEXICAN_ZONES.test(device.timeZone)) return "MX";
  if (device.timeZone && SPANISH_ZONES.test(device.timeZone)) return "ES";
  for (const tag of device.languages) {
    const region = tag.split("-")[1]?.toUpperCase();
    if (region === "MX" || region === "ES") return region;
  }
  return null;
}
