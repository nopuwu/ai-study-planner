import { useEffect, useState } from 'react';
import type { Quiz, QuizAttempt, QuizAttemptSummary, QuizOptionKey, Subject } from '../api/types';
import {
  generateQuiz,
  getQuizAttempts,
  getQuizzes,
  getSubjects,
  submitQuizAttempt,
} from '../api/endpoints';

// Testowy, nieostylowany widok quizów (issue #25): lista, rozwiązywanie i wynik liczony na serwerze.
// Służy tylko do sprawdzenia działania backendu; docelowy UI powstanie osobno.

// Tailwind zeruje style przeglądarki, więc minimalne ramki, żeby było widać kontrolki.
const TEST_CONTROL = { border: '1px solid #999', padding: '2px 6px', margin: '2px' };
export function QuizView() {
  const [quizzes, setQuizzes] = useState<Quiz[]>([]);
  const [subjects, setSubjects] = useState<Subject[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');

  const [subjectId, setSubjectId] = useState<number | ''>('');
  const [questionCount, setQuestionCount] = useState(5);
  const [generating, setGenerating] = useState(false);

  const [activeQuiz, setActiveQuiz] = useState<Quiz | null>(null);
  const [answers, setAnswers] = useState<Record<number, QuizOptionKey>>({});
  const [submitting, setSubmitting] = useState(false);
  const [result, setResult] = useState<QuizAttempt | null>(null);
  const [history, setHistory] = useState<QuizAttemptSummary[]>([]);

  const loadData = async () => {
    setLoading(true);
    setError('');
    try {
      const [quizList, subjectList] = await Promise.all([getQuizzes(), getSubjects()]);
      setQuizzes(quizList);
      setSubjects(subjectList);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Nie udało się pobrać quizów.');
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    loadData();
  }, []);

  const subjectName = (id: number) => subjects.find((s) => s.id === id)?.name ?? `Przedmiot #${id}`;

  const handleGenerate = async () => {
    if (subjectId === '') return;
    setGenerating(true);
    setError('');
    try {
      const quiz = await generateQuiz({ subject_id: subjectId, question_count: questionCount });
      setQuizzes((prev) => [quiz, ...prev]);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Nie udało się wygenerować quizu.');
    } finally {
      setGenerating(false);
    }
  };

  const openQuiz = async (quiz: Quiz) => {
    setActiveQuiz(quiz);
    setAnswers({});
    setResult(null);
    setError('');
    try {
      setHistory(await getQuizAttempts(quiz.id));
    } catch {
      setHistory([]);
    }
  };

  const closeQuiz = () => {
    setActiveQuiz(null);
    setAnswers({});
    setResult(null);
    setHistory([]);
    setError('');
  };

  const handleSubmit = async () => {
    if (!activeQuiz) return;
    setSubmitting(true);
    setError('');
    try {
      const attempt = await submitQuizAttempt(
        activeQuiz.id,
        activeQuiz.questions.map((q) => ({ question_id: q.id, chosen_option: answers[q.id] })),
      );
      setResult(attempt);
      setHistory(await getQuizAttempts(activeQuiz.id));
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Nie udało się zapisać odpowiedzi.');
    } finally {
      setSubmitting(false);
    }
  };

  if (loading) {
    return <p>Ładowanie quizów...</p>;
  }

  // --- Wynik podejścia ---
  if (activeQuiz && result) {
    return (
      <div>
        <button style={TEST_CONTROL} onClick={closeQuiz}>
          ← Wróć do listy
        </button>
        <h2>{activeQuiz.title}</h2>
        <p>
          Wynik: <strong>{result.score}%</strong> ({result.correct_count}/{result.total_questions})
        </p>
        <ol>
          {result.answers.map((a) => (
            <li key={a.question_id} style={{ marginBottom: 8 }}>
              <p>
                {a.position}. {a.question_text}
              </p>
              <p style={{ color: a.is_correct ? 'green' : 'red' }}>
                Twoja odpowiedź: {a.chosen_option}) {a.options[a.chosen_option]}{' '}
                {a.is_correct ? '✓' : '✗'}
              </p>
              {!a.is_correct && (
                <p>
                  Poprawna: {a.correct_option}) {a.options[a.correct_option]}
                </p>
              )}
              {a.explanation && <p>{a.explanation}</p>}
            </li>
          ))}
        </ol>
        <button style={TEST_CONTROL}
          onClick={() => openQuiz(activeQuiz)}
        >
          Rozwiąż ponownie
        </button>
      </div>
    );
  }

  // --- Rozwiązywanie ---
  if (activeQuiz) {
    const allAnswered = activeQuiz.questions.every((q) => answers[q.id]);
    return (
      <div>
        <button style={TEST_CONTROL} onClick={closeQuiz}>
          ← Wróć do listy
        </button>
        <h2>{activeQuiz.title}</h2>

        {history.length > 0 && (
          <p>
            Poprzednie podejścia: {history.map((h) => `${h.score}%`).join(', ')}
          </p>
        )}

        <ol>
          {[...activeQuiz.questions]
            .sort((a, b) => a.position - b.position)
            .map((q) => (
              <li key={q.id} style={{ marginBottom: 8 }}>
                <p>
                  {q.position}. {q.question_text}
                </p>
                {Object.entries(q.options).map(([key, text]) => (
                  <label key={key} style={{ display: 'block' }}>
                    <input
                      type="radio"
                      name={`q-${q.id}`}
                      checked={answers[q.id] === key}
                      onChange={() => setAnswers((prev) => ({ ...prev, [q.id]: key as QuizOptionKey }))}
                    />
                    <span>
                      {key}) {text}
                    </span>
                  </label>
                ))}
              </li>
            ))}
        </ol>

        {error && <p style={{ color: 'red' }}>{error}</p>}

        <button style={TEST_CONTROL}
          onClick={handleSubmit}
          disabled={!allAnswered || submitting}
        >
          {submitting ? 'Sprawdzanie...' : 'Sprawdź odpowiedzi'}
        </button>
        {!allAnswered && <p>Odpowiedz na wszystkie pytania.</p>}
      </div>
    );
  }

  // --- Lista quizów ---
  return (
    <div>
      <h2>Quizy [TEST]</h2>
      <p>Widok testowy – tylko do sprawdzenia, czy rozwiązywanie quizu działa.</p>

      <fieldset style={{ border: '1px solid #999', padding: 8 }}>
        <legend>Nowy quiz</legend>
        {subjects.length === 0 ? (
          <p>Najpierw dodaj przedmiot i materiały.</p>
        ) : (
          <div>
            <select
              style={TEST_CONTROL}
              value={subjectId}
              onChange={(e) => setSubjectId(e.target.value ? Number(e.target.value) : '')}
            >
              <option value="">Wybierz przedmiot</option>
              {subjects.map((s) => (
                <option key={s.id} value={s.id}>
                  {s.name}
                </option>
              ))}
            </select>
            <label>
              Pytań:
              <input
                type="number"
                style={TEST_CONTROL}
                min={1}
                max={20}
                value={questionCount}
                onChange={(e) => setQuestionCount(Math.min(20, Math.max(1, Number(e.target.value) || 1)))}
              />
            </label>
            <button style={TEST_CONTROL}
              onClick={handleGenerate}
              disabled={subjectId === '' || generating}
            >
              {generating ? 'Generowanie...' : 'Generuj quiz'}
            </button>
          </div>
        )}
      </fieldset>

      {error && <p style={{ color: 'red' }}>{error}</p>}

      {quizzes.length === 0 ? (
        <p>Nie masz jeszcze żadnych quizów.</p>
      ) : (
        <ul>
          {quizzes.map((quiz) => (
            <li key={quiz.id} style={{ borderBottom: '1px solid #ccc', padding: 4 }}>
              <div>
                <p>{quiz.title}</p>
                <p>
                  {subjectName(quiz.subject_id)} · {quiz.questions.length} pytań
                </p>
              </div>
              <button style={TEST_CONTROL}
                onClick={() => openQuiz(quiz)}
              >
                Rozwiąż
              </button>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}
