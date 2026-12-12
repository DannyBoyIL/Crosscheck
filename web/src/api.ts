// The shapes returned by src/crosscheck/api.py.

export type Route = 'docs' | 'sql' | 'both';

export interface Example {
  route: Route | 'none';
  question: string;
}

export interface Source {
  file: string;
  section: string;
  text: string;
}

export interface SqlResult {
  query: string;
  columns: string[];
  rows: (string | number | null)[][];
  error: string | null;
}

export interface Answer {
  question: string;
  answer: string;
  answerable: boolean;
  route: Route;
  missing_from_db: string[];
  sources: Source[];
  sql: SqlResult | null;
  seconds: number;
  /** A replayed example answer (demo mode), not a live call. */
  recorded: boolean;
}

export interface DemoSettings {
  demo: boolean;
  live_enabled: boolean;
  request_access_url: string | null;
}

export const QUESTION_MAX = 300;

async function errorMessage(response: Response): Promise<string> {
  try {
    const body = await response.json();
    if (typeof body.detail === 'string') return body.detail;
  } catch {
    // not JSON: fall through
  }
  return `The server answered ${response.status}. Try again in a minute.`;
}

export async function getExamples(): Promise<Example[]> {
  const response = await fetch('/api/examples');
  return response.ok ? response.json() : [];
}

export async function getDemoSettings(): Promise<DemoSettings> {
  const response = await fetch('/api/demo');
  return response.ok ? response.json() : { demo: false, live_enabled: true, request_access_url: null };
}

export async function ask(question: string, accessCode: string): Promise<Answer> {
  const headers: Record<string, string> = { 'Content-Type': 'application/json' };
  if (accessCode) headers['X-Access-Code'] = accessCode;
  const response = await fetch('/api/ask', { method: 'POST', headers, body: JSON.stringify({ question }) });
  if (!response.ok) throw new Error(await errorMessage(response));
  return response.json();
}

const ACCESS_REQUEST_SUBJECT = 'Crosscheck demo: access code request';
const ACCESS_REQUEST_BODY = `Hi,

I'd like an access code to ask my own questions in the Crosscheck demo.

Name:
Company and role:
What I'd like to try:

Thanks`;

// A plain mailto link opens an empty email; this one opens it ready to send. A link that already
// sets its own subject or body, or is not an email address, is left as it is.
export function accessRequestHref(url: string): string {
  if (!url.startsWith('mailto:') || url.includes('?')) return url;
  const subject = encodeURIComponent(ACCESS_REQUEST_SUBJECT);
  const body = encodeURIComponent(ACCESS_REQUEST_BODY);
  return `${url}?subject=${subject}&body=${body}`;
}
