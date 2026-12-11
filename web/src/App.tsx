import { type FormEvent, useEffect, useState } from 'react';
import { type Answer, type Example, QUESTION_MAX, ask, getExamples } from './api';
import { HowItGotThere } from './HowItGotThere';

const EXAMPLE_LABELS: Record<Example['route'], string> = {
  docs: 'documents',
  sql: 'database',
  both: 'documents + database',
  none: 'not in the sources',
};

export function App() {
  const [question, setQuestion] = useState('');
  const [examples, setExamples] = useState<Example[]>([]);
  const [answer, setAnswer] = useState<Answer | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);

  useEffect(() => {
    getExamples().then(setExamples, () => setExamples([]));
  }, []);

  async function submit(text: string) {
    const trimmed = text.trim();
    if (trimmed.length < 3 || loading) return;
    setLoading(true);
    setError(null);
    setAnswer(null);
    try {
      setAnswer(await ask(trimmed));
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
          {!answer.answerable && <span className="badge warn">Not in the sources</span>}
          <p className="answer">{answer.answer}</p>
          <HowItGotThere answer={answer} />
        </section>
      )}
    </main>
  );
}
