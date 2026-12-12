import type { Answer, Route, SqlResult } from './api';

const ROUTES: Record<Route, string> = {
  docs: 'Documents only: the question is about a rule, price or feature.',
  sql: 'Database only: the question is a count or list, and every term in it is a column.',
  both: 'Documents first for the rule, then the database for the count.',
};

function SqlBlock({ sql }: { sql: SqlResult }) {
  return (
    <div>
      <h3>SQL it ran (read-only)</h3>
      <pre>
        <code>{sql.query}</code>
      </pre>
      {sql.error ? (
        <p className="error">The query failed: {sql.error}</p>
      ) : (
        <div className="table-wrap">
          <table>
            <thead>
              <tr>
                {sql.columns.map((column) => (
                  <th key={column}>{column}</th>
                ))}
              </tr>
            </thead>
            <tbody>
              {sql.rows.map((row, index) => (
                <tr key={index}>
                  {row.map((value, column) => (
                    <td key={column}>{value ?? '—'}</td>
                  ))}
                </tr>
              ))}
            </tbody>
          </table>
          {sql.rows.length === 0 && <p className="muted small">No rows.</p>}
        </div>
      )}
    </div>
  );
}

export function HowItGotThere({ answer }: { answer: Answer }) {
  return (
    <div className="how" aria-label="How it got there">
      <h2>How it got there</h2>

      <div>
        <h3>Route</h3>
        <p>
          <span className="badge">{answer.route}</span> {ROUTES[answer.route]}
        </p>
        {answer.missing_from_db.length > 0 && (
          <p className="muted small">Looked up in the documents first: {answer.missing_from_db.join(', ')}</p>
        )}
      </div>

      {answer.sources.length > 0 && (
        <div>
          <h3>Document sections it read</h3>
          <ul className="sources">
            {answer.sources.map((source) => (
              <li key={`${source.file}|${source.section}`}>
                <details>
                  <summary>
                    {source.file} › {source.section}
                  </summary>
                  <p className="source-text">{source.text}</p>
                </details>
              </li>
            ))}
          </ul>
        </div>
      )}

      {answer.sql && <SqlBlock sql={answer.sql} />}

      <p className="muted small">
        {answer.recorded
          ? `Recorded from a live run that took ${answer.seconds} seconds.`
          : `Answered in ${answer.seconds} seconds.`}
      </p>
    </div>
  );
}
