import { useEffect, useMemo, useState } from 'react';
import {
  AlertCircle,
  ArrowLeft,
  Award,
  BookOpen,
  CheckCircle2,
  ChevronDown,
  ChevronUp,
  Clock,
  FileText,
  HelpCircle,
  History,
  Info,
  Play,
  RotateCcw,
  Sparkles,
  XCircle,
} from 'lucide-react';
import {
  generateQuiz,
  getMaterials,
  getQuizAttempt,
  getQuizAttempts,
  getQuizzes,
  getSubjects,
  submitQuizAttempt,
} from '../api/endpoints';
import type {
  Material,
  Quiz,
  QuizAnswerSubmission,
  QuizAttempt,
  QuizAttemptSummary,
  QuizDifficulty,
  QuizOptionKey,
  Subject,
} from '../api/types';

const OPTION_ORDER: QuizOptionKey[] = ['A', 'B', 'C', 'D'];

const DIFFICULTY_LABELS: Record<QuizDifficulty, string> = {
  easy: 'Podstawowy',
  medium: 'Średni',
  hard: 'Zaawansowany',
};

function formatUtcDateTime(dateStr: string | null): string {
  if (!dateStr) return '—';
  const hasZone = /([zZ]|[+-]\d{2}:\d{2})$/.test(dateStr);
  const normalized = hasZone ? dateStr : `${dateStr}Z`;
  return new Date(normalized).toLocaleString('pl-PL', {
    day: 'numeric',
    month: 'short',
    year: 'numeric',
    hour: '2-digit',
    minute: '2-digit',
  });
}

function getErrorMessage(err: unknown, fallback: string): string {
  if (err instanceof Error && err.message) {
    return err.message;
  }
  return fallback;
}

function sortedOptionEntries(options: Record<string, string>): [string, string][] {
  return Object.entries(options).sort(([a], [b]) => {
    const idxA = OPTION_ORDER.indexOf(a as QuizOptionKey);
    const idxB = OPTION_ORDER.indexOf(b as QuizOptionKey);
    if (idxA !== -1 && idxB !== -1) return idxA - idxB;
    return a.localeCompare(b);
  });
}

export function QuizView() {
  const [quizzes, setQuizzes] = useState<Quiz[]>([]);
  const [subjects, setSubjects] = useState<Subject[]>([]);
  const [materialsBySubject, setMaterialsBySubject] = useState<Record<number, Material[]>>({});
  const [loadingMaterialsFor, setLoadingMaterialsFor] = useState<number | null>(null);

  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');
  const [subjectFilter, setSubjectFilter] = useState<string>('all');

  // Formularz generowania quizu
  const [generatorOpen, setGeneratorOpen] = useState(false);
  const [formSubjectId, setFormSubjectId] = useState<number | ''>('');
  const [selectedMaterialIds, setSelectedMaterialIds] = useState<number[]>([]);
  const [sourceText, setSourceText] = useState('');
  const [questionCount, setQuestionCount] = useState(5);
  const [difficulty, setDifficulty] = useState<QuizDifficulty>('medium');
  const [notes, setNotes] = useState('');
  const [generating, setGenerating] = useState(false);
  const [generateError, setGenerateError] = useState('');

  // Leniwa historia podejść na liście
  const [expandedHistoryQuizIds, setExpandedHistoryQuizIds] = useState<number[]>([]);
  const [attemptsByQuizId, setAttemptsByQuizId] = useState<Record<number, QuizAttemptSummary[]>>({});
  const [loadingHistoryQuizId, setLoadingHistoryQuizId] = useState<number | null>(null);
  const [loadingAttemptId, setLoadingAttemptId] = useState<number | null>(null);

  // Aktywne rozwiązywanie / wynik
  const [activeQuiz, setActiveQuiz] = useState<Quiz | null>(null);
  const [answers, setAnswers] = useState<Record<number, QuizOptionKey>>({});
  const [submitting, setSubmitting] = useState(false);
  const [submitError, setSubmitError] = useState('');
  const [activeAttempt, setActiveAttempt] = useState<QuizAttempt | null>(null);

  useEffect(() => {
    const loadInitialData = async () => {
      try {
        setLoading(true);
        setError('');
        const [loadedQuizzes, loadedSubjects] = await Promise.all([
          getQuizzes(),
          getSubjects(),
        ]);
        setQuizzes(loadedQuizzes);
        setSubjects(loadedSubjects);
        if (loadedQuizzes.length === 0) {
          setGeneratorOpen(true);
        }
      } catch (err) {
        setError(getErrorMessage(err, 'Nie udało się pobrać listy quizów.'));
      } finally {
        setLoading(false);
      }
    };

    loadInitialData();
  }, []);

  const subjectNamesById = useMemo(() => {
    const map: Record<number, string> = {};
    for (const subject of subjects) {
      map[subject.id] = subject.name;
    }
    return map;
  }, [subjects]);

  const filteredQuizzes = useMemo(() => {
    if (subjectFilter === 'all') return quizzes;
    const filterId = Number(subjectFilter);
    return quizzes.filter((quiz) => quiz.subject_id === filterId);
  }, [quizzes, subjectFilter]);

  const formMaterials = useMemo(() => {
    if (formSubjectId === '') return [];
    return materialsBySubject[formSubjectId] ?? [];
  }, [formSubjectId, materialsBySubject]);

  const onlyMetadataMaterialsSelected = useMemo(() => {
    if (selectedMaterialIds.length === 0 || sourceText.trim().length > 0) {
      return false;
    }
    const selected = formMaterials.filter((m) => selectedMaterialIds.includes(m.id));
    return selected.length > 0 && selected.every((m) => !m.has_extracted_text);
  }, [formMaterials, selectedMaterialIds, sourceText]);

  const handleFormSubjectChange = async (value: string) => {
    const nextId = value ? Number(value) : '';
    setFormSubjectId(nextId);
    setSelectedMaterialIds([]);

    if (nextId !== '' && materialsBySubject[nextId] === undefined) {
      try {
        setLoadingMaterialsFor(nextId);
        const mats = await getMaterials(nextId);
        setMaterialsBySubject((prev) => ({ ...prev, [nextId]: mats }));
      } catch {
        setMaterialsBySubject((prev) => ({ ...prev, [nextId]: [] }));
      } finally {
        setLoadingMaterialsFor(null);
      }
    }
  };

  const toggleMaterialSelection = (materialId: number) => {
    setSelectedMaterialIds((prev) =>
      prev.includes(materialId)
        ? prev.filter((id) => id !== materialId)
        : [...prev, materialId]
    );
  };

  const openQuiz = (quiz: Quiz) => {
    setActiveQuiz(quiz);
    setAnswers({});
    setActiveAttempt(null);
    setSubmitError('');
  };

  const backToList = () => {
    setActiveQuiz(null);
    setActiveAttempt(null);
    setAnswers({});
    setSubmitError('');
  };

  const handleGenerateQuiz = async (e: React.FormEvent) => {
    e.preventDefault();
    setGenerateError('');

    if (formSubjectId === '') {
      setGenerateError('Wybierz przedmiot, dla którego chcesz wygenerować quiz.');
      return;
    }

    try {
      setGenerating(true);
      const created = await generateQuiz({
        subject_id: formSubjectId,
        material_ids: selectedMaterialIds.length > 0 ? selectedMaterialIds : undefined,
        source_text: sourceText.trim() || undefined,
        question_count: questionCount,
        difficulty,
        notes: notes.trim() || undefined,
      });

      setQuizzes((prev) => [created, ...prev]);
      setGeneratorOpen(false);
      setSourceText('');
      setNotes('');
      setSelectedMaterialIds([]);
      openQuiz(created);
    } catch (err) {
      setGenerateError(getErrorMessage(err, 'Nie udało się wygenerować quizu.'));
    } finally {
      setGenerating(false);
    }
  };

  const toggleQuizHistory = async (quizId: number) => {
    const isExpanded = expandedHistoryQuizIds.includes(quizId);
    if (isExpanded) {
      setExpandedHistoryQuizIds((prev) => prev.filter((id) => id !== quizId));
      return;
    }

    setExpandedHistoryQuizIds((prev) => [...prev, quizId]);
    if (attemptsByQuizId[quizId] !== undefined) {
      return;
    }

    try {
      setLoadingHistoryQuizId(quizId);
      const loaded = await getQuizAttempts(quizId);
      setAttemptsByQuizId((prev) => ({ ...prev, [quizId]: loaded }));
    } catch (err) {
      setError(getErrorMessage(err, 'Nie udało się pobrać historii podejść.'));
    } finally {
      setLoadingHistoryQuizId(null);
    }
  };

  const handleOpenHistoryAttempt = async (quiz: Quiz, attemptId: number) => {
    try {
      setError('');
      setLoadingAttemptId(attemptId);
      const detail = await getQuizAttempt(quiz.id, attemptId);
      setActiveQuiz(quiz);
      setActiveAttempt(detail);
      setSubmitError('');
    } catch (err) {
      setError(getErrorMessage(err, 'Nie udało się wczytać szczegółów podejścia.'));
    } finally {
      setLoadingAttemptId(null);
    }
  };

  const handleSubmitAttempt = async () => {
    if (!activeQuiz || submitting) return;
    setSubmitError('');

    const payload: QuizAnswerSubmission[] = activeQuiz.questions.map((q) => ({
      question_id: q.id,
      chosen_option: answers[q.id],
    }));

    try {
      setSubmitting(true);
      const result = await submitQuizAttempt(activeQuiz.id, payload);
      setActiveAttempt(result);
      setAttemptsByQuizId((prev) => {
        const existing = prev[activeQuiz.id];
        if (!existing) return prev;
        const summary: QuizAttemptSummary = {
          id: result.id,
          quiz_id: result.quiz_id,
          score: result.score,
          correct_count: result.correct_count,
          total_questions: result.total_questions,
          started_at: result.started_at,
          finished_at: result.finished_at,
        };
        return { ...prev, [activeQuiz.id]: [summary, ...existing] };
      });
    } catch (err) {
      setSubmitError(getErrorMessage(err, 'Nie udało się zapisać odpowiedzi quizu.'));
    } finally {
      setSubmitting(false);
    }
  };

  if (loading) {
    return (
      <div role="status" className="p-6 text-gray-500">
        Ładowanie quizów...
      </div>
    );
  }

  // --- EKRAN 3: WYNIK I WYJAŚNIENIA ---
  if (activeQuiz && activeAttempt) {
    const sortedResults = [...activeAttempt.answers].sort((a, b) => a.position - b.position);
    const scoreRounded = Math.round(activeAttempt.score);

    return (
      <div className="space-y-6">
        <div className="flex flex-wrap items-center justify-between gap-4 border-b border-gray-100 pb-5">
          <div className="space-y-1">
            <button
              type="button"
              onClick={backToList}
              className="inline-flex items-center gap-1.5 text-sm font-medium text-gray-500 hover:text-gray-900 transition cursor-pointer"
            >
              <ArrowLeft size={16} />
              <span>Wróć do listy quizów</span>
            </button>
            <h1 className="text-2xl font-bold text-gray-900">{activeQuiz.title}</h1>
          </div>

          <div className="flex items-center gap-3">
            <button
              type="button"
              onClick={() => openQuiz(activeQuiz)}
              className="inline-flex items-center gap-2 px-4 py-2.5 bg-blue-600 hover:bg-blue-700 text-white rounded-xl font-medium text-sm transition shadow-xs cursor-pointer"
            >
              <RotateCcw size={16} />
              <span>Rozwiąż ponownie</span>
            </button>
          </div>
        </div>

        {/* Podsumowanie wyniku */}
        <div className="bg-white border border-gray-200/80 rounded-2xl p-6 shadow-xs space-y-4">
          <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-4">
            <div className="flex items-center gap-4">
              <div
                className={`w-14 h-14 rounded-2xl flex items-center justify-center shrink-0 ${
                  scoreRounded >= 70
                    ? 'bg-emerald-50 text-emerald-600'
                    : scoreRounded >= 40
                    ? 'bg-amber-50 text-amber-600'
                    : 'bg-red-50 text-red-600'
                }`}
              >
                <Award size={28} />
              </div>
              <div>
                <div className="text-sm font-medium text-gray-500">Twój wynik</div>
                <div className="text-3xl font-bold text-gray-900">
                  {activeAttempt.score}%{' '}
                  <span className="text-base font-medium text-gray-500">
                    ({activeAttempt.correct_count} z {activeAttempt.total_questions} poprawnych)
                  </span>
                </div>
              </div>
            </div>

            <div className="text-xs text-gray-500 inline-flex items-center gap-1.5">
              <Clock size={14} />
              <span>Zakończono: {formatUtcDateTime(activeAttempt.finished_at ?? activeAttempt.started_at)}</span>
            </div>
          </div>

          <div className="h-2.5 w-full bg-gray-100 rounded-full overflow-hidden">
            <div
              className={`h-full rounded-full transition-all duration-300 ${
                scoreRounded >= 70
                  ? 'bg-emerald-500'
                  : scoreRounded >= 40
                  ? 'bg-amber-500'
                  : 'bg-red-500'
              }`}
              style={{ width: `${Math.min(100, Math.max(0, activeAttempt.score))}%` }}
            />
          </div>
        </div>

        {/* Szczegółowe odpowiedzi i wyjaśnienia */}
        <div className="space-y-4">
          {sortedResults.map((item) => (
            <section
              key={item.question_id}
              className={`bg-white border rounded-2xl p-6 shadow-xs space-y-4 ${
                item.is_correct ? 'border-emerald-200/80' : 'border-red-200/80'
              }`}
            >
              <div className="flex items-start justify-between gap-4">
                <h2 className="font-semibold text-gray-900">
                  <span className="text-gray-400 mr-2">{item.position}.</span>
                  {item.question_text}
                </h2>
                <span
                  className={`inline-flex items-center gap-1.5 text-xs font-semibold px-2.5 py-1 rounded-full shrink-0 border ${
                    item.is_correct
                      ? 'bg-emerald-50 text-emerald-700 border-emerald-200'
                      : 'bg-red-50 text-red-700 border-red-200'
                  }`}
                >
                  {item.is_correct ? <CheckCircle2 size={14} /> : <XCircle size={14} />}
                  <span>{item.is_correct ? 'Poprawna' : 'Błędna'}</span>
                </span>
              </div>

              <div className="grid grid-cols-1 sm:grid-cols-2 gap-2.5">
                {sortedOptionEntries(item.options).map(([key, text]) => {
                  const isChosen = item.chosen_option === key;
                  const isCorrectOption = item.correct_option === key;

                  let cardClasses = 'bg-gray-50/70 border-gray-200 text-gray-700';
                  if (isCorrectOption) {
                    cardClasses = 'bg-emerald-50 border-emerald-300 text-emerald-950 font-medium';
                  } else if (isChosen && !item.is_correct) {
                    cardClasses = 'bg-red-50 border-red-300 text-red-950';
                  }

                  return (
                    <div
                      key={key}
                      className={`p-3 rounded-xl border text-sm flex items-start justify-between gap-2 ${cardClasses}`}
                    >
                      <div>
                        <span className="font-bold mr-2">{key})</span>
                        <span>{text}</span>
                      </div>
                      {isCorrectOption && (
                        <span className="text-[11px] font-semibold text-emerald-700 shrink-0">
                          Poprawna
                        </span>
                      )}
                      {isChosen && !isCorrectOption && (
                        <span className="text-[11px] font-semibold text-red-700 shrink-0">
                          Twój wybór
                        </span>
                      )}
                    </div>
                  );
                })}
              </div>

              <div className="bg-blue-50/70 border border-blue-100 rounded-xl p-4">
                <div className="flex items-center gap-2 text-xs font-semibold uppercase tracking-wide text-blue-800 mb-1">
                  <Sparkles size={14} className="text-blue-600" />
                  <span>Wyjaśnienie</span>
                </div>
                <p className="text-sm text-blue-950/90 leading-relaxed">
                  {item.explanation || 'Brak dodatkowego wyjaśnienia dla tego pytania.'}
                </p>
              </div>
            </section>
          ))}
        </div>
      </div>
    );
  }

  // --- EKRAN 2: ROZWIĄZYWANIE QUIZU ---
  if (activeQuiz) {
    const sortedQuestions = [...activeQuiz.questions].sort((a, b) => a.position - b.position);
    const totalQuestions = sortedQuestions.length;
    const answeredCount = sortedQuestions.filter((q) => Boolean(answers[q.id])).length;
    const remainingCount = totalQuestions - answeredCount;
    const progressPercent =
      totalQuestions > 0 ? Math.round((answeredCount / totalQuestions) * 100) : 0;

    return (
      <div className="space-y-6">
        <div className="flex flex-wrap items-center justify-between gap-4 border-b border-gray-100 pb-5">
          <div className="space-y-1">
            <button
              type="button"
              onClick={backToList}
              className="inline-flex items-center gap-1.5 text-sm font-medium text-gray-500 hover:text-gray-900 transition cursor-pointer"
            >
              <ArrowLeft size={16} />
              <span>Wróć do listy quizów</span>
            </button>
            <h1 className="text-2xl font-bold text-gray-900">{activeQuiz.title}</h1>
            <div className="text-xs text-gray-500">
              {subjectNamesById[activeQuiz.subject_id] || 'Przedmiot'} • {totalQuestions} pytań
            </div>
          </div>
        </div>

        {/* Pasek postępu */}
        <div className="bg-white border border-gray-200/80 rounded-2xl p-4 shadow-xs space-y-2">
          <div className="flex justify-between text-xs font-semibold text-gray-600">
            <span>Postęp odpowiedzi</span>
            <span>
              {answeredCount} z {totalQuestions} zaznaczonych ({progressPercent}%)
            </span>
          </div>
          <div className="h-2 w-full bg-gray-100 rounded-full overflow-hidden">
            <div
              className="h-full bg-blue-600 rounded-full transition-all duration-300"
              style={{ width: `${progressPercent}%` }}
            />
          </div>
        </div>

        {/* Lista pytań */}
        <div className="space-y-5">
          {sortedQuestions.map((question) => (
            <section
              key={question.id}
              className="bg-white border border-gray-200/80 rounded-2xl p-6 shadow-xs space-y-4"
            >
              <h2 className="font-semibold text-gray-900">
                <span className="text-blue-600 mr-2">{question.position}.</span>
                {question.question_text}
              </h2>

              <div className="grid grid-cols-1 sm:grid-cols-2 gap-2.5">
                {sortedOptionEntries(question.options).map(([key, text]) => {
                  const isSelected = answers[question.id] === key;
                  return (
                    <label
                      key={key}
                      className={`flex items-start gap-3 p-3.5 rounded-xl border text-sm cursor-pointer transition ${
                        isSelected
                          ? 'bg-blue-50 border-blue-400 text-blue-950 font-medium shadow-2xs'
                          : 'bg-gray-50/60 border-gray-200 text-gray-700 hover:bg-gray-50'
                      }`}
                    >
                      <input
                        type="radio"
                        name={`question-${question.id}`}
                        value={key}
                        checked={isSelected}
                        onChange={() =>
                          setAnswers((prev) => ({
                            ...prev,
                            [question.id]: key as QuizOptionKey,
                          }))
                        }
                        className="mt-0.5 w-4 h-4 text-blue-600 border-gray-300"
                      />
                      <div>
                        <span className="font-bold mr-1.5">{key})</span>
                        <span>{text}</span>
                      </div>
                    </label>
                  );
                })}
              </div>
            </section>
          ))}
        </div>

        {submitError && (
          <div className="flex items-center gap-2 p-4 bg-red-50 border border-red-200 text-red-700 rounded-xl text-sm">
            <AlertCircle size={18} className="shrink-0" />
            <span>{submitError}</span>
          </div>
        )}

        <div className="flex flex-col sm:flex-row items-start sm:items-center justify-between gap-3 bg-white border border-gray-200/80 rounded-2xl p-5 shadow-xs">
          <div className="text-sm text-gray-600">
            {remainingCount > 0
              ? `Pozostało pytań do zaznaczenia: ${remainingCount}`
              : 'Wszystkie pytania zostały zaznaczone. Możesz sprawdzić wynik.'}
          </div>
          <button
            type="button"
            disabled={remainingCount > 0 || submitting || totalQuestions === 0}
            onClick={handleSubmitAttempt}
            className="inline-flex items-center gap-2 px-5 py-2.5 bg-blue-600 hover:bg-blue-700 text-white rounded-xl font-medium text-sm transition shadow-xs disabled:opacity-50 cursor-pointer"
          >
            <CheckCircle2 size={16} />
            <span>{submitting ? 'Sprawdzanie...' : 'Sprawdź odpowiedzi'}</span>
          </button>
        </div>
      </div>
    );
  }

  // --- EKRAN 1: LISTA QUIZÓW I GENERATOR ---
  return (
    <div className="space-y-6">
      <div className="flex flex-col sm:flex-row justify-between items-start sm:items-center gap-4 border-b border-gray-100 pb-5">
        <div>
          <h1 className="text-2xl font-bold text-gray-900">Quizy powtórkowe</h1>
          <p className="text-gray-500 text-sm mt-1">
            Generuj pytania z przedmiotów lub wgranych materiałów i sprawdzaj wiedzę z wyjaśnieniami AI.
          </p>
        </div>

        <button
          type="button"
          onClick={() => setGeneratorOpen((prev) => !prev)}
          className="flex items-center gap-2 px-4 py-2.5 bg-blue-600 hover:bg-blue-700 text-white rounded-xl font-medium text-sm transition shadow-xs cursor-pointer"
        >
          <Sparkles size={16} />
          <span>Wygeneruj quiz</span>
          {generatorOpen ? <ChevronUp size={16} /> : <ChevronDown size={16} />}
        </button>
      </div>

      {error && (
        <div className="flex items-center gap-2 p-4 bg-red-50 border border-red-200 text-red-700 rounded-xl text-sm">
          <AlertCircle size={18} className="shrink-0" />
          <span>{error}</span>
        </div>
      )}

      {/* Zwijany formularz generowania quizu */}
      {generatorOpen && (
        <form
          onSubmit={handleGenerateQuiz}
          className="bg-white border border-blue-100 rounded-2xl p-6 shadow-xs space-y-5"
        >
          <div>
            <h2 className="text-lg font-semibold text-gray-900">Nowy quiz AI</h2>
            <p className="text-xs text-gray-500 mt-0.5">
              Wybierz przedmiot oraz opcjonalnie materiały z bazy lub własny fragment notatek.
            </p>
          </div>

          <div className="grid grid-cols-1 md:grid-cols-3 gap-4">
            <div>
              <label
                htmlFor="quiz-subject"
                className="block text-sm font-medium text-gray-700 mb-1.5"
              >
                Przedmiot
              </label>
              <select
                id="quiz-subject"
                required
                value={formSubjectId}
                onChange={(e) => handleFormSubjectChange(e.target.value)}
                className="w-full px-3.5 py-2.5 bg-white border border-gray-200 rounded-xl text-sm focus:ring-2 focus:ring-blue-500 outline-none cursor-pointer"
              >
                <option value="">Wybierz przedmiot...</option>
                {subjects.map((subject) => (
                  <option key={subject.id} value={subject.id}>
                    {subject.name}
                  </option>
                ))}
              </select>
            </div>

            <div>
              <label
                htmlFor="quiz-count"
                className="block text-sm font-medium text-gray-700 mb-1.5"
              >
                Liczba pytań (1–20)
              </label>
              <input
                id="quiz-count"
                type="number"
                min={1}
                max={20}
                value={questionCount}
                onChange={(e) =>
                  setQuestionCount(Math.min(20, Math.max(1, Number(e.target.value) || 1)))
                }
                className="w-full px-3.5 py-2.5 border border-gray-200 rounded-xl text-sm focus:ring-2 focus:ring-blue-500 outline-none"
              />
            </div>

            <div>
              <label
                htmlFor="quiz-difficulty"
                className="block text-sm font-medium text-gray-700 mb-1.5"
              >
                Poziom trudności
              </label>
              <select
                id="quiz-difficulty"
                value={difficulty}
                onChange={(e) => setDifficulty(e.target.value as QuizDifficulty)}
                className="w-full px-3.5 py-2.5 bg-white border border-gray-200 rounded-xl text-sm focus:ring-2 focus:ring-blue-500 outline-none cursor-pointer"
              >
                {(Object.keys(DIFFICULTY_LABELS) as QuizDifficulty[]).map((key) => (
                  <option key={key} value={key}>
                    {DIFFICULTY_LABELS[key]}
                  </option>
                ))}
              </select>
            </div>
          </div>

          {/* Wybór materiałów z przedmiotu */}
          {formSubjectId !== '' && (
            <div className="space-y-2">
              <div className="text-sm font-medium text-gray-700">
                Materiały przedmiotu (opcjonalnie)
              </div>
              {loadingMaterialsFor === formSubjectId ? (
                <div className="text-xs text-gray-500">Ładowanie materiałów...</div>
              ) : formMaterials.length === 0 ? (
                <p className="text-xs text-gray-500">
                  Brak zapisanych materiałów dla tego przedmiotu. Quiz może powstać na podstawie opisu przedmiotu lub wklejonego tekstu.
                </p>
              ) : (
                <div className="grid grid-cols-1 sm:grid-cols-2 gap-2.5">
                  {formMaterials.map((mat) => {
                    const checked = selectedMaterialIds.includes(mat.id);
                    return (
                      <label
                        key={mat.id}
                        className={`flex items-start gap-3 p-3 rounded-xl border text-sm cursor-pointer transition ${
                          checked
                            ? 'bg-blue-50/60 border-blue-200 text-gray-900'
                            : 'bg-gray-50/50 border-gray-200 text-gray-700'
                        }`}
                      >
                        <input
                          type="checkbox"
                          checked={checked}
                          onChange={() => toggleMaterialSelection(mat.id)}
                          className="mt-0.5 w-4 h-4 text-blue-600 rounded border-gray-300"
                        />
                        <div className="min-w-0 flex-1 space-y-1">
                          <div className="font-medium truncate">{mat.title}</div>
                          <div className="flex flex-wrap items-center gap-1.5 text-[11px]">
                            <span className="uppercase px-1.5 py-0.5 rounded bg-gray-100 text-gray-600 font-semibold">
                              {mat.type}
                            </span>
                            {mat.has_extracted_text ? (
                              <span className="px-2 py-0.5 rounded-full bg-emerald-50 text-emerald-700 font-medium">
                                Z treścią tekstu
                              </span>
                            ) : (
                              <span className="px-2 py-0.5 rounded-full bg-slate-100 text-slate-600 font-medium">
                                Tylko metadane
                              </span>
                            )}
                          </div>
                        </div>
                      </label>
                    );
                  })}
                </div>
              )}

              {onlyMetadataMaterialsSelected && (
                <div className="flex items-start gap-2 p-3 bg-amber-50 border border-amber-200 text-amber-800 rounded-xl text-xs">
                  <Info size={15} className="shrink-0 mt-0.5" />
                  <span>
                    Wybrane materiały nie zawierają wyekstrahowanej treści — quiz powstanie na podstawie ich tytułów oraz przedmiotu (możesz też wkleić notatki poniżej).
                  </span>
                </div>
              )}
            </div>
          )}

          <div>
            <label
              htmlFor="quiz-source-text"
              className="block text-sm font-medium text-gray-700 mb-1.5"
            >
              Wklejony tekst lub notatki (opcjonalnie)
            </label>
            <textarea
              id="quiz-source-text"
              rows={3}
              maxLength={12000}
              value={sourceText}
              onChange={(e) => setSourceText(e.target.value)}
              placeholder="Wklej fragment wykładu lub notatek, z których AI ma ułożyć pytania..."
              className="w-full px-3.5 py-2.5 border border-gray-200 rounded-xl text-sm focus:ring-2 focus:ring-blue-500 outline-none resize-y"
            />
          </div>

          <div>
            <label
              htmlFor="quiz-notes"
              className="block text-sm font-medium text-gray-700 mb-1.5"
            >
              Dodatkowe wskazówki dla AI (opcjonalnie)
            </label>
            <input
              id="quiz-notes"
              type="text"
              maxLength={2000}
              value={notes}
              onChange={(e) => setNotes(e.target.value)}
              placeholder="Np. Skup się na definicjach i przykładach obliczeniowych..."
              className="w-full px-3.5 py-2.5 border border-gray-200 rounded-xl text-sm focus:ring-2 focus:ring-blue-500 outline-none"
            />
          </div>

          {generateError && (
            <div className="flex items-center gap-2 p-3 bg-red-50 border border-red-200 text-red-700 rounded-xl text-sm">
              <AlertCircle size={16} className="shrink-0" />
              <span>{generateError}</span>
            </div>
          )}

          <div className="flex justify-end gap-3">
            <button
              type="button"
              onClick={() => setGeneratorOpen(false)}
              className="px-4 py-2 text-sm font-medium text-gray-600 hover:bg-gray-100 rounded-xl transition cursor-pointer"
            >
              Anuluj
            </button>
            <button
              type="submit"
              disabled={generating || subjects.length === 0}
              className="flex items-center gap-2 px-5 py-2 bg-blue-600 hover:bg-blue-700 text-white rounded-xl font-medium text-sm transition disabled:opacity-50 cursor-pointer"
            >
              <Sparkles size={16} />
              <span>{generating ? 'Generowanie quizu...' : 'Utwórz quiz'}</span>
            </button>
          </div>
        </form>
      )}

      {/* Filtr po przedmiocie */}
      {quizzes.length > 0 && (
        <div className="flex items-center justify-between gap-4">
          <div className="text-sm text-gray-500 font-medium">
            Liczba quizów: <span className="text-gray-900 font-semibold">{filteredQuizzes.length}</span>
          </div>
          <select
            aria-label="Filtruj quizy po przedmiocie"
            value={subjectFilter}
            onChange={(e) => setSubjectFilter(e.target.value)}
            className="px-3 py-2 bg-white border border-gray-200 rounded-xl text-sm font-medium text-gray-700 focus:ring-2 focus:ring-blue-500 outline-none cursor-pointer"
          >
            <option value="all">Wszystkie przedmioty</option>
            {subjects.map((subject) => (
              <option key={subject.id} value={String(subject.id)}>
                {subject.name}
              </option>
            ))}
          </select>
        </div>
      )}

      {/* Lista quizów */}
      {filteredQuizzes.length === 0 ? (
        <div className="bg-white border border-gray-200/80 rounded-2xl p-10 text-center space-y-3">
          <div className="w-12 h-12 mx-auto rounded-2xl bg-blue-50 text-blue-600 flex items-center justify-center">
            <HelpCircle size={24} />
          </div>
          <h2 className="text-lg font-semibold text-gray-900">Brak wygenerowanych quizów</h2>
          <p className="text-sm text-gray-500 max-w-md mx-auto">
            {subjects.length === 0
              ? 'Dodaj najpierw przedmiot i opcjonalnie materiały w zakładce „Przedmioty i materiały”.'
              : 'Kliknij „Wygeneruj quiz”, aby AI przygotowało pytania jednokrotnego wyboru wraz z wyjaśnieniami.'}
          </p>
        </div>
      ) : (
        <div className="space-y-4">
          {filteredQuizzes.map((quiz) => {
            const historyExpanded = expandedHistoryQuizIds.includes(quiz.id);
            const attempts = attemptsByQuizId[quiz.id];

            return (
              <article
                key={quiz.id}
                className="bg-white border border-gray-200/80 rounded-2xl p-5 shadow-xs space-y-4"
              >
                <div className="flex flex-col md:flex-row md:items-center justify-between gap-4">
                  <div className="space-y-1.5 min-w-0">
                    <div className="flex flex-wrap items-center gap-2">
                      <span className="inline-flex items-center gap-1 text-xs font-semibold px-2.5 py-0.5 rounded-full bg-slate-100 text-slate-700">
                        <BookOpen size={12} />
                        {subjectNamesById[quiz.subject_id] || `Przedmiot #${quiz.subject_id}`}
                      </span>
                      <span className="inline-flex items-center gap-1 text-xs font-medium px-2.5 py-0.5 rounded-full bg-blue-50 text-blue-700">
                        <FileText size={12} />
                        {quiz.questions.length} pytań
                      </span>
                      <span className="text-xs text-gray-400">
                        Utworzono: {formatUtcDateTime(quiz.created_at)}
                      </span>
                    </div>

                    <h3 className="text-lg font-semibold text-gray-900 truncate">{quiz.title}</h3>
                  </div>

                  <div className="flex flex-wrap items-center gap-2 shrink-0">
                    <button
                      type="button"
                      onClick={() => toggleQuizHistory(quiz.id)}
                      className="inline-flex items-center gap-1.5 px-3.5 py-2 rounded-xl text-xs font-semibold bg-white hover:bg-gray-50 text-gray-700 border border-gray-200 transition cursor-pointer"
                    >
                      <History size={14} />
                      <span>Historia podejść</span>
                      {historyExpanded ? <ChevronUp size={14} /> : <ChevronDown size={14} />}
                    </button>

                    <button
                      type="button"
                      onClick={() => openQuiz(quiz)}
                      className="inline-flex items-center gap-1.5 px-4 py-2 rounded-xl text-xs font-semibold bg-blue-600 hover:bg-blue-700 text-white transition shadow-xs cursor-pointer"
                    >
                      <Play size={14} />
                      <span>Rozwiąż</span>
                    </button>
                  </div>
                </div>

                {historyExpanded && (
                  <div className="border-t border-gray-100 pt-4">
                    {loadingHistoryQuizId === quiz.id ? (
                      <div className="text-xs text-gray-500">Ładowanie historii podejść...</div>
                    ) : !attempts || attempts.length === 0 ? (
                      <div className="text-xs text-gray-500">
                        Nie masz jeszcze zapisanych podejść do tego quizu.
                      </div>
                    ) : (
                      <div className="space-y-2">
                        <div className="text-xs font-semibold uppercase tracking-wider text-gray-400">
                          Poprzednie podejścia
                        </div>
                        <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-2.5">
                          {attempts.map((attempt) => (
                            <button
                              key={attempt.id}
                              type="button"
                              disabled={loadingAttemptId === attempt.id}
                              onClick={() => handleOpenHistoryAttempt(quiz, attempt.id)}
                              className="flex items-center justify-between p-3 rounded-xl border border-gray-200 hover:border-blue-300 hover:bg-blue-50/40 text-left transition cursor-pointer disabled:opacity-50"
                            >
                              <div>
                                <div className="text-sm font-bold text-gray-900">
                                  {attempt.score}%{' '}
                                  <span className="text-xs font-medium text-gray-500">
                                    ({attempt.correct_count}/{attempt.total_questions})
                                  </span>
                                </div>
                                <div className="text-[11px] text-gray-500">
                                  {formatUtcDateTime(attempt.finished_at ?? attempt.started_at)}
                                </div>
                              </div>
                              <span className="text-xs font-semibold text-blue-600">
                                {loadingAttemptId === attempt.id ? 'Ładowanie...' : 'Podgląd'}
                              </span>
                            </button>
                          ))}
                        </div>
                      </div>
                    )}
                  </div>
                )}
              </article>
            );
          })}
        </div>
      )}
    </div>
  );
}
