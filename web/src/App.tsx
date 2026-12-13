import { type FormEvent, useEffect, useState } from 'react';
import {
  type Answer,
  type DemoSettings,
  type Example,
  QUESTION_MAX,
  accessRequestHref,
  ask,
  getDemoSettings,
  getExamples,
} from './api';
import { HowItGotThere } from './HowItGotThere';

const EXAMPLE_LABELS: Record<Example['route'], string> = {
  docs: 'documents',
  sql: 'database',
  both: 'documents + database',
  none: 'not in the sources',
};

const CODE_KEY = 'crosscheck-access-code';

export function App() {
  const [question, setQuestion] = useState('');
  const [examples, setExamples] = useState<Example[]>([]);
  const [demo, setDemo] = useState<DemoSettings | null>(null);
  const [accessCode, setAccessCode] = useState(() => localStorage.getItem(CODE_KEY) ?? '');
  const [answer, setAnswer] = useState<Answer | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);

  useEffect(() => {
    getExamples().then(setExamples, () => setExamples([]));
    getDemoSettings().then(setDemo, () => setDemo(null));
  }, []);

  const isExample = examples.some((example) => example.question === question.trim());
  // In the public demo, a typed question goes to OpenAI live and needs a personal access code.
  const needsCode = demo?.demo === true && !isExample && question.trim().length > 0;

  function changeCode(value: string) {
    setAccessCode(value);
    if (value) localStorage.setItem(CODE_KEY, value);
    else localStorage.removeItem(CODE_KEY);
  }

  async function submit(text: string) {
    const trimmed = text.trim();
    if (trimmed.length < 3 || loading) return;
    setLoading(true);
    setError(null);
    setAnswer(null);
    try {
      setAnswer(await ask(trimmed, accessCode.trim()));
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : 'Something went wrong. Try again.');
    } finally {
      setLoading(false);
    }
  }

  function onSubmit(event: FormEvent) {
    event.preventDefault();
    submit(question);
  }

  function useExample(example: Example) {
    setQuestion(example.question);
    submit(example.question);
  }

  return (
    <main>
      <header>
        <h1>Crosscheck</h1>
        <p className="muted">
          Ask about Nimbus Analytics, a made-up BI company. Answers come from its policy documents, its
          database, or both, and show how they got there.
        </p>
      </header>

      <form onSubmit={onSubmit} className="card">
        <label htmlFor="question">Question</label>
        <textarea
          id="question"
          value={question}
          maxLength={QUESTION_MAX}
          rows={2}
          placeholder="How many P1 tickets from Enterprise customers missed their first response target?"
          onChange={(event) => setQuestion(event.target.value)}
          onKeyDown={(event) => {
            if (event.key === 'Enter' && !event.shiftKey) {
              event.preventDefault();
              submit(question);
            }
          }}
        />
        {needsCode && (
          <div className="access">
            {demo?.live_enabled ? (
              <>
                <label htmlFor="access-code">Access code</label>
                <input
                  id="access-code"
                  type="password"
                  autoComplete="off"
                  value={accessCode}
                  onChange={(event) => changeCode(event.target.value)}
                />
                <span className="muted small">
                  Your own questions go to OpenAI live and need a personal code.{' '}
                  {demo.request_access_url && (
                    <a href={accessRequestHref(demo.request_access_url)}>Request one</a>
                  )}
                </span>
              </>
            ) : (
              <span className="muted small">This demo answers the example questions only.</span>
            )}
          </div>
        )}
        <div className="row">
          <span className="muted small">
            {question.length}/{QUESTION_MAX}
          </span>
          <button type="submit" disabled={loading || question.trim().length < 3}>
            {loading ? 'Answering…' : 'Ask'}
          </button>
        </div>
        {examples.length > 0 && (
          <div className="examples" aria-label="Example questions">
            <span className="muted small">Try:</span>
            {examples.map((example) => (
              <button
                key={example.question}
                type="button"
                className="example"
                disabled={loading}
                onClick={() => useExample(example)}
              >
                {example.question}
                <span className="tag">{EXAMPLE_LABELS[example.route]}</span>
              </button>
            ))}
          </div>
        )}
        {demo?.demo && demo.live_enabled && demo.request_access_url && !needsCode && (
          <p className="muted small request">
            Want to ask your own questions?{' '}
            <a href={accessRequestHref(demo.request_access_url)}>Request an access code</a>
          </p>
        )}
      </form>

      {loading && (
        <p className="muted" role="status">
          Routing the question, reading the sources and writing the answer. This takes about 5 seconds.
        </p>
      )}
      {error && (
        <p className="error" role="alert">
          {error}
        </p>
      )}
      {answer && (
        <section className="card" aria-label="Answer">
          <div className="badges">
            {answer.recorded && (
              <span
                className="badge"
                title="Replayed from a real run of the pipeline: no model call, no cost"
              >
                Recorded answer
              </span>
            )}
            {!answer.answerable && <span className="badge warn">Not in the sources</span>}
          </div>
          <p className="answer">{answer.answer}</p>
          <HowItGotThere answer={answer} />
        </section>
      )}
    </main>
  );
}
