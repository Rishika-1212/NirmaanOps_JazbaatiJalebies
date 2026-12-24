// Fails when a language is missing copy, a placeholder differs, or wording that
// accuses someone slips in. Run by `npm run check:i18n` and the Docker build.
import { readFileSync } from "node:fs";

const LOCALES = ["en", "mr", "hi", "hi-Latn"];
const FORBIDDEN = [
  "fraud detected",
  "theft",
  "stolen",
  "payment frozen",
  "fake location",
  "proven wastage",
];

function flatten(node, path = "", out = new Map()) {
  for (const [key, value] of Object.entries(node)) {
    const full = path ? `${path}.${key}` : key;
    if (typeof value === "string") out.set(full, value);
    else flatten(value, full, out);
  }
  return out;
}

const placeholders = (text) => (text.match(/\{\w+/g) ?? []).sort().join();
const load = (locale) =>
  flatten(JSON.parse(readFileSync(new URL(`../messages/${locale}.json`, import.meta.url), "utf8")));

const reference = load("en");
const problems = [];

for (const locale of LOCALES) {
  const messages = load(locale);
  for (const [key, text] of reference) {
    const own = messages.get(key);
    if (!own?.trim()) problems.push(`${locale}: missing ${key}`);
    else if (placeholders(own) !== placeholders(text))
      problems.push(`${locale}: placeholders differ in ${key}`);
  }
  for (const [key, text] of messages) {
    if (!reference.has(key)) problems.push(`${locale}: ${key} is not in en.json`);
    for (const phrase of FORBIDDEN)
      if (text.toLowerCase().includes(phrase)) problems.push(`${locale}: "${phrase}" in ${key}`);
  }
}

if (problems.length > 0) {
  console.error(problems.join("\n"));
  process.exit(1);
}
console.log(`${reference.size} messages in ${LOCALES.length} languages`);
