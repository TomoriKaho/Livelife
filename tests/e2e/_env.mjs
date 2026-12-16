// Shared output/credentials locations for the real-chain E2E drivers.
// All generated files live under tests/e2e/.out/ (git-ignored) unless overridden.
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const HERE = path.dirname(fileURLToPath(import.meta.url));
export const OUT_DIR = process.env.E2E_OUT_DIR
  ? path.resolve(process.env.E2E_OUT_DIR)
  : path.join(HERE, '.out');
fs.mkdirSync(OUT_DIR, { recursive: true });

export const CREDENTIALS_FILE = process.env.E2E_CREDENTIALS
  ? path.resolve(process.env.E2E_CREDENTIALS)
  : path.join(OUT_DIR, 'onboarding-credentials.json');
export const ACTIVITIES_FILE = process.env.E2E_ACTIVITIES
  ? path.resolve(process.env.E2E_ACTIVITIES)
  : path.join(OUT_DIR, 'seed-activities.json');
export const outFile = name => process.env.E2E_OUT ?? path.join(OUT_DIR, name);
