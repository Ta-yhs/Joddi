import { en, type TranslationDictionary } from "./en.ts";
import { th } from "./th.ts";

export type { TranslationDictionary };
export type SupportedLanguage = "en" | "th";

export const dictionaries: Record<SupportedLanguage, TranslationDictionary> = {
  en,
  th,
};

export function getDictionary(language: SupportedLanguage = "en"): TranslationDictionary {
  return dictionaries[language] ?? en;
}
