import { useEffect, useMemo, useState } from 'react';
import {
  AlertCircle,
  BookOpen,
  Calendar,
  CheckCircle2,
  ChevronDown,
  ChevronUp,
  Clock,
  FileText,
  RotateCcw,
  SkipForward,
  Sparkles,
} from 'lucide-react';
import {
  generatePlan,
  getExams,
  getMaterials,
  getPlans,
  getSubjects,
  updateTaskStatus,
} from '../api/endpoints';
import type {
  Exam,
  Material,
  StudyPlan,
  StudyPlanTask,
  Subject,
  TaskStatus,
} from '../api/types';

type TaskFilter = 'all' | TaskStatus;

const STATUS_LABELS: Record<TaskStatus, string> = {
  planned: 'Zaplanowane',
  completed: 'Wykonane',
  skipped: 'Pominięte',
};

const STATUS_BADGE_CLASSES: Record<TaskStatus, string> = {
  planned: 'bg-blue-50 text-blue-700 border-blue-200',
  completed: 'bg-emerald-50 text-emerald-700 border-emerald-200',
  skipped: 'bg-amber-50 text-amber-700 border-amber-200',
};

function formatDateLabel(dateStr: string): string {
  const [year, month, day] = dateStr.split('-').map(Number);
  const dateObj = new Date(year, month - 1, day);
  return dateObj.toLocaleDateString('pl-PL', {
    weekday: 'long',
    day: 'numeric',
    month: 'long',
    year: 'numeric',
  });
}

function formatExamDateShort(dateStr: string): string {
  return new Date(dateStr).toLocaleDateString('pl-PL', {
    day: 'numeric',
    month: 'short',
    year: 'numeric',
  });
}

function getErrorMessage(err: unknown, fallback: string): string {
  if (err instanceof Error && err.message) {
    return err.message;
  }
  return fallback;
}

export function PlanView() {
  const [plans, setPlans] = useState<StudyPlan[]>([]);
  const [selectedPlanId, setSelectedPlanId] = useState<number | null>(null);
  const [subjects, setSubjects] = useState<Subject[]>([]);
  const [exams, setExams] = useState<Exam[]>([]);
  const [materialsById, setMaterialsById] = useState<Record<number, Material>>({});

  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');
  const [taskError, setTaskError] = useState('');

  // Generowanie planu
  const [generatorOpen, setGeneratorOpen] = useState(false);
  const [selectedExamIds, setSelectedExamIds] = useState<number[]>([]);
  const [notes, setNotes] = useState('');
  const [generating, setGenerating] = useState(false);
  const [generateError, setGenerateError] = useState('');

  // Filtrowanie i aktualizacja statusu zadań
  const [statusFilter, setStatusFilter] = useState<TaskFilter>('all');
  const [updatingTaskId, setUpdatingTaskId] = useState<number | null>(null);
  const [startOfTodayMs] = useState(() => {
    const d = new Date();
    d.setHours(0, 0, 0, 0);
    return d.getTime();
  });

  const upcomingExams = useMemo(() => {
    return exams
      .filter((exam) => new Date(exam.exam_at).getTime() >= startOfTodayMs)
      .sort((a, b) => new Date(a.exam_at).getTime() - new Date(b.exam_at).getTime());
  }, [exams, startOfTodayMs]);

  useEffect(() => {
    const loadPlanData = async () => {
      try {
        setLoading(true);
        setError('');
        const [loadedPlans, loadedSubjects, loadedExams] = await Promise.all([
          getPlans(),
          getSubjects(),
          getExams(),
        ]);

        setPlans(loadedPlans);
        setSubjects(loadedSubjects);
        setExams(loadedExams);

        const activePlan =
          loadedPlans.find((plan) => plan.status === 'active') ?? loadedPlans[0] ?? null;
        setSelectedPlanId(activePlan ? activePlan.id : null);
        if (loadedPlans.length === 0) {
          setGeneratorOpen(true);
        }

        const startOfToday = new Date();
        startOfToday.setHours(0, 0, 0, 0);
        const upcomingIds = loadedExams
          .filter((exam) => new Date(exam.exam_at).getTime() >= startOfToday.getTime())
          .map((exam) => exam.id);
        setSelectedExamIds(upcomingIds);

        const materialMap: Record<number, Material> = {};
        await Promise.all(
          loadedSubjects.map(async (subject) => {
            try {
              const mats = await getMaterials(subject.id);
              for (const mat of mats) {
                materialMap[mat.id] = mat;
              }
            } catch {
              // Ignoruj pojedyncze błędy pobierania materiałów
            }
          })
        );
        setMaterialsById(materialMap);
      } catch (err) {
        setError(getErrorMessage(err, 'Nie udało się pobrać planów nauki.'));
      } finally {
        setLoading(false);
      }
    };

    loadPlanData();
  }, []);

  const selectedPlan = useMemo(() => {
    if (plans.length === 0) return null;
    return plans.find((plan) => plan.id === selectedPlanId) ?? plans[0];
  }, [plans, selectedPlanId]);

  const subjectNamesById = useMemo(() => {
    const map: Record<number, string> = {};
    for (const subject of subjects) {
      map[subject.id] = subject.name;
    }
    return map;
  }, [subjects]);

  const planStats = useMemo(() => {
    const tasks = selectedPlan?.tasks ?? [];
    const total = tasks.length;
    const completed = tasks.filter((t) => t.status === 'completed').length;
    const skipped = tasks.filter((t) => t.status === 'skipped').length;
    const planned = tasks.filter((t) => t.status === 'planned').length;
    const progressPercent = total > 0 ? Math.round((completed / total) * 100) : 0;
    return { total, completed, skipped, planned, progressPercent };
  }, [selectedPlan]);

  const groupedTasks = useMemo(() => {
    if (!selectedPlan) return [];
    const filtered =
      statusFilter === 'all'
        ? selectedPlan.tasks
        : selectedPlan.tasks.filter((task) => task.status === statusFilter);

    const byDate: Record<string, StudyPlanTask[]> = {};
    for (const task of filtered) {
      if (!byDate[task.scheduled_date]) {
        byDate[task.scheduled_date] = [];
      }
      byDate[task.scheduled_date].push(task);
    }

    return Object.keys(byDate)
      .sort((a, b) => a.localeCompare(b))
      .map((dateKey) => ({
        date: dateKey,
        tasks: [...byDate[dateKey]].sort((a, b) => a.id - b.id),
      }));
  }, [selectedPlan, statusFilter]);

  const toggleExamSelection = (examId: number) => {
    setSelectedExamIds((prev) =>
      prev.includes(examId) ? prev.filter((id) => id !== examId) : [...prev, examId]
    );
  };

  const handleGeneratePlan = async (e: React.FormEvent) => {
    e.preventDefault();
    setGenerateError('');

    if (upcomingExams.length > 0 && selectedExamIds.length === 0) {
      setGenerateError('Wybierz co najmniej jeden egzamin, aby ułożyć plan.');
      return;
    }

    try {
      setGenerating(true);
      const timezoneName = Intl.DateTimeFormat().resolvedOptions().timeZone;
      const created = await generatePlan({
        exam_ids: selectedExamIds.length > 0 ? selectedExamIds : undefined,
        notes: notes.trim() || undefined,
        timezone_name: timezoneName || undefined,
      });

      setPlans((prev) => [
        created,
        ...prev.map((plan) =>
          plan.status === 'active' ? { ...plan, status: 'archived' } : plan
        ),
      ]);
      setSelectedPlanId(created.id);
      setStatusFilter('all');
      setNotes('');
      setGeneratorOpen(false);
    } catch (err) {
      setGenerateError(getErrorMessage(err, 'Nie udało się wygenerować planu nauki.'));
    } finally {
      setGenerating(false);
    }
  };

  const handleStatusChange = async (taskId: number, newStatus: TaskStatus) => {
    if (!selectedPlan || updatingTaskId !== null) return;
    setTaskError('');
    setUpdatingTaskId(taskId);

    try {
      const updatedTask = await updateTaskStatus(taskId, newStatus);
      setPlans((prev) =>
        prev.map((plan) =>
          plan.id === selectedPlan.id
            ? {
                ...plan,
                tasks: plan.tasks.map((task) =>
                  task.id === updatedTask.id ? updatedTask : task
                ),
              }
            : plan
        )
      );
    } catch (err) {
      setTaskError(getErrorMessage(err, 'Nie udało się zaktualizować statusu zadania.'));
    } finally {
      setUpdatingTaskId(null);
    }
  };

  if (loading) {
    return (
      <div role="status" className="p-6 text-gray-500">
        Ładowanie planu nauki...
      </div>
    );
  }

  return (
    <div className="space-y-6">
      {/* Nagłówek */}
      <div className="flex flex-col sm:flex-row justify-between items-start sm:items-center gap-4 border-b border-gray-100 pb-5">
        <div>
          <h1 className="text-2xl font-bold text-gray-900">Plan nauki</h1>
          <p className="text-gray-500 text-sm mt-1">
            Harmonogram zadań ułożony przez AI do terminów egzaminów z uwzględnieniem Twojej dostępności.
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-3">
          {plans.length > 1 && (
            <select
              aria-label="Wybierz plan nauki"
              value={selectedPlan?.id ?? ''}
              onChange={(e) => setSelectedPlanId(Number(e.target.value))}
              className="px-3 py-2 bg-white border border-gray-200 rounded-xl text-sm font-medium text-gray-700 focus:ring-2 focus:ring-blue-500 outline-none cursor-pointer"
            >
              {plans.map((plan) => (
                <option key={plan.id} value={plan.id}>
                  Plan #{plan.id} ({plan.period_start} – {plan.period_end})
                  {plan.status === 'active' ? ' • Aktywny' : ' • Zarchiwizowany'}
                </option>
              ))}
            </select>
          )}

          <button
            type="button"
            onClick={() => setGeneratorOpen((prev) => !prev)}
            className="flex items-center gap-2 px-4 py-2.5 bg-blue-600 hover:bg-blue-700 text-white rounded-xl font-medium text-sm transition shadow-xs cursor-pointer"
          >
            <Sparkles size={16} />
            <span>Wygeneruj plan</span>
            {generatorOpen ? <ChevronUp size={16} /> : <ChevronDown size={16} />}
          </button>
        </div>
      </div>

      {error && (
        <div className="flex items-center gap-2 p-4 bg-red-50 border border-red-200 text-red-700 rounded-xl text-sm">
          <AlertCircle size={18} className="shrink-0" />
          <span>{error}</span>
        </div>
      )}

      {/* Zwijany formularz generowania planu */}
      {generatorOpen && (
        <form
          onSubmit={handleGeneratePlan}
          className="bg-white border border-blue-100 rounded-2xl p-6 shadow-xs space-y-5"
        >
          <div className="flex items-center justify-between">
            <div>
              <h2 className="text-lg font-semibold text-gray-900">Opcje generowania planu</h2>
              <p className="text-xs text-gray-500 mt-0.5">
                Wybierz egzaminy do uwzględnienia i dodaj opcjonalne wskazówki dla modelu AI.
              </p>
            </div>
          </div>

          <div>
            <div className="text-sm font-medium text-gray-700 mb-2">Nadchodzące egzaminy</div>
            {upcomingExams.length === 0 ? (
              <p className="text-sm text-amber-700 bg-amber-50 border border-amber-200 rounded-xl p-3">
                Brak nadchodzących egzaminów. Dodaj najpierw egzamin w zakładce „Egzaminy”.
              </p>
            ) : (
              <div className="grid grid-cols-1 sm:grid-cols-2 gap-2.5">
                {upcomingExams.map((exam) => {
                  const checked = selectedExamIds.includes(exam.id);
                  return (
                    <label
                      key={exam.id}
                      className={`flex items-start gap-3 p-3 rounded-xl border text-sm cursor-pointer transition ${
                        checked
                          ? 'bg-blue-50/60 border-blue-200 text-gray-900'
                          : 'bg-gray-50/50 border-gray-200 text-gray-600'
                      }`}
                    >
                      <input
                        type="checkbox"
                        checked={checked}
                        onChange={() => toggleExamSelection(exam.id)}
                        className="mt-0.5 w-4 h-4 text-blue-600 rounded border-gray-300"
                      />
                      <div className="min-w-0">
                        <div className="font-medium truncate">{exam.title}</div>
                        <div className="text-xs text-gray-500">
                          {subjectNamesById[exam.subject_id] || 'Przedmiot'} •{' '}
                          {formatExamDateShort(exam.exam_at)}
                        </div>
                      </div>
                    </label>
                  );
                })}
              </div>
            )}
          </div>

          <div>
            <label
              htmlFor="plan-notes"
              className="block text-sm font-medium text-gray-700 mb-1.5"
            >
              Dodatkowe uwagi dla AI (opcjonalnie)
            </label>
            <textarea
              id="plan-notes"
              rows={2}
              maxLength={2000}
              value={notes}
              onChange={(e) => setNotes(e.target.value)}
              placeholder="Np. Skup się najpierw na całkach, wolę krótsze sesje po 45 minut..."
              className="w-full px-3.5 py-2.5 border border-gray-200 rounded-xl text-sm focus:ring-2 focus:ring-blue-500 outline-none resize-y"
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
              disabled={generating || upcomingExams.length === 0}
              className="flex items-center gap-2 px-5 py-2 bg-blue-600 hover:bg-blue-700 text-white rounded-xl font-medium text-sm transition disabled:opacity-50 cursor-pointer"
            >
              <Sparkles size={16} />
              <span>{generating ? 'Układanie planu...' : 'Ułóż plan nauki'}</span>
            </button>
          </div>
        </form>
      )}

      {/* Brak planów */}
      {!selectedPlan ? (
        <div className="bg-white border border-gray-200/80 rounded-2xl p-10 text-center space-y-3">
          <div className="w-12 h-12 mx-auto rounded-2xl bg-blue-50 text-blue-600 flex items-center justify-center">
            <Calendar size={24} />
          </div>
          <h2 className="text-lg font-semibold text-gray-900">Nie masz jeszcze planu nauki</h2>
          <p className="text-sm text-gray-500 max-w-md mx-auto">
            Dodaj przedmioty, egzaminy oraz dostępność czasową, a następnie kliknij „Ułóż plan nauki”, aby otrzymać harmonogram z wyjaśnieniem.
          </p>
        </div>
      ) : (
        <>
          {/* Wyjaśnienie planu i postęp */}
          <div className="bg-white border border-gray-200/80 rounded-2xl p-6 shadow-xs space-y-5">
            <div className="flex flex-col md:flex-row md:items-center justify-between gap-4">
              <div className="flex items-center gap-3 flex-wrap">
                <span
                  className={`text-xs font-semibold px-2.5 py-1 rounded-full border ${
                    selectedPlan.status === 'active'
                      ? 'bg-emerald-50 text-emerald-700 border-emerald-200'
                      : 'bg-gray-100 text-gray-600 border-gray-200'
                  }`}
                >
                  {selectedPlan.status === 'active' ? 'Aktywny plan' : 'Zarchiwizowany'}
                </span>
                <span className="inline-flex items-center gap-1.5 text-sm text-gray-600 font-medium">
                  <Calendar size={15} className="text-blue-600" />
                  {selectedPlan.period_start} – {selectedPlan.period_end}
                </span>
              </div>

              <div className="flex items-center gap-4 text-xs font-medium text-gray-600">
                <span className="text-emerald-700">Wykonane: {planStats.completed}</span>
                <span className="text-amber-700">Pominięte: {planStats.skipped}</span>
                <span className="text-blue-700">Zaplanowane: {planStats.planned}</span>
              </div>
            </div>

            {/* Pasek postępu */}
            <div>
              <div className="flex justify-between text-xs font-semibold text-gray-600 mb-1.5">
                <span>Postęp realizacji zadań</span>
                <span>
                  {planStats.completed} z {planStats.total} ({planStats.progressPercent}%)
                </span>
              </div>
              <div className="h-2 w-full bg-gray-100 rounded-full overflow-hidden">
                <div
                  className="h-full bg-emerald-500 rounded-full transition-all duration-300"
                  style={{ width: `${planStats.progressPercent}%` }}
                />
              </div>
            </div>

            {/* Wyjaśnienie planu */}
            <div className="bg-gradient-to-br from-blue-50/80 to-indigo-50/60 border border-blue-100 rounded-xl p-4">
              <div className="flex items-center gap-2 text-sm font-semibold text-blue-900 mb-1.5">
                <Sparkles size={16} className="text-blue-600 shrink-0" />
                <span>Wyjaśnienie planu</span>
              </div>
              <p className="text-sm text-blue-950/90 leading-relaxed whitespace-pre-line">
                {selectedPlan.explanation || 'Brak dodatkowego wyjaśnienia dla tego planu.'}
              </p>
            </div>
          </div>

          {/* Filtry statusu */}
          <div className="flex flex-wrap items-center justify-between gap-3">
            <div className="flex flex-wrap gap-2">
              {(
                [
                  { key: 'all', label: `Wszystkie (${planStats.total})` },
                  { key: 'planned', label: `Zaplanowane (${planStats.planned})` },
                  { key: 'completed', label: `Wykonane (${planStats.completed})` },
                  { key: 'skipped', label: `Pominięte (${planStats.skipped})` },
                ] as { key: TaskFilter; label: string }[]
              ).map((tab) => (
                <button
                  key={tab.key}
                  type="button"
                  onClick={() => setStatusFilter(tab.key)}
                  className={`px-3.5 py-1.5 rounded-xl text-xs font-semibold transition cursor-pointer ${
                    statusFilter === tab.key
                      ? 'bg-blue-600 text-white shadow-2xs'
                      : 'bg-white border border-gray-200 text-gray-600 hover:bg-gray-50'
                  }`}
                >
                  {tab.label}
                </button>
              ))}
            </div>
          </div>

          {taskError && (
            <div className="flex items-center gap-2 p-3 bg-red-50 border border-red-200 text-red-700 rounded-xl text-sm">
              <AlertCircle size={16} className="shrink-0" />
              <span>{taskError}</span>
            </div>
          )}

          {/* Lista zadań pogrupowana po dniach */}
          {groupedTasks.length === 0 ? (
            <div className="bg-white border border-gray-200/80 rounded-2xl p-8 text-center text-sm text-gray-500">
              Brak zadań spełniających wybrane kryterium filtrowania.
            </div>
          ) : (
            <div className="space-y-5">
              {groupedTasks.map((group) => {
                const totalMinutes = group.tasks.reduce(
                  (sum, task) => sum + task.duration_min,
                  0
                );
                return (
                  <section
                    key={group.date}
                    className="bg-white border border-gray-200/80 rounded-2xl overflow-hidden shadow-xs"
                  >
                    <header className="px-5 py-3.5 bg-gray-50/80 border-b border-gray-100 flex items-center justify-between gap-4">
                      <h3 className="font-semibold text-gray-900 capitalize text-sm">
                        {formatDateLabel(group.date)}
                      </h3>
                      <span className="text-xs font-medium text-gray-500 inline-flex items-center gap-1">
                        <Clock size={13} />
                        Łącznie: {totalMinutes} min
                      </span>
                    </header>

                    <ul className="divide-y divide-gray-100">
                      {group.tasks.map((task) => {
                        const taskStatus = (
                          task.status === 'completed' || task.status === 'skipped'
                            ? task.status
                            : 'planned'
                        ) as TaskStatus;
                        const material =
                          task.material_id !== null ? materialsById[task.material_id] : undefined;
                        const isUpdating = updatingTaskId === task.id;

                        return (
                          <li
                            key={task.id}
                            className={`p-5 flex flex-col lg:flex-row lg:items-center justify-between gap-4 transition ${
                              taskStatus === 'completed'
                                ? 'bg-emerald-50/20'
                                : taskStatus === 'skipped'
                                ? 'bg-gray-50/60'
                                : ''
                            }`}
                          >
                            <div className="space-y-1.5 min-w-0">
                              <div className="flex flex-wrap items-center gap-2">
                                <span className="inline-flex items-center gap-1 text-xs font-semibold px-2.5 py-0.5 rounded-full bg-slate-100 text-slate-700">
                                  <BookOpen size={12} />
                                  {subjectNamesById[task.subject_id] || `Przedmiot #${task.subject_id}`}
                                </span>
                                {material && (
                                  <span className="inline-flex items-center gap-1 text-xs font-medium px-2.5 py-0.5 rounded-full bg-indigo-50 text-indigo-700">
                                    <FileText size={12} />
                                    {material.title}
                                  </span>
                                )}
                                <span
                                  className={`text-xs font-semibold px-2.5 py-0.5 rounded-full border ${STATUS_BADGE_CLASSES[taskStatus]}`}
                                >
                                  {STATUS_LABELS[taskStatus]}
                                </span>
                              </div>

                              <div
                                className={`font-medium text-gray-900 ${
                                  taskStatus === 'completed'
                                    ? 'line-through text-gray-500'
                                    : taskStatus === 'skipped'
                                    ? 'text-gray-500'
                                    : ''
                                }`}
                              >
                                {task.title}
                              </div>

                              <div className="text-xs text-gray-500 inline-flex items-center gap-1.5">
                                <Clock size={13} />
                                <span>{task.duration_min} min</span>
                              </div>
                            </div>

                            <div className="flex flex-wrap items-center gap-2 shrink-0">
                              {taskStatus !== 'completed' && (
                                <button
                                  type="button"
                                  disabled={isUpdating}
                                  onClick={() => handleStatusChange(task.id, 'completed')}
                                  className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg text-xs font-semibold bg-emerald-600 hover:bg-emerald-700 text-white transition disabled:opacity-50 cursor-pointer"
                                >
                                  <CheckCircle2 size={14} />
                                  <span>Wykonane</span>
                                </button>
                              )}
                              {taskStatus !== 'skipped' && (
                                <button
                                  type="button"
                                  disabled={isUpdating}
                                  onClick={() => handleStatusChange(task.id, 'skipped')}
                                  className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg text-xs font-semibold bg-amber-50 hover:bg-amber-100 text-amber-800 border border-amber-200 transition disabled:opacity-50 cursor-pointer"
                                >
                                  <SkipForward size={14} />
                                  <span>Pominięte</span>
                                </button>
                              )}
                              {taskStatus !== 'planned' && (
                                <button
                                  type="button"
                                  disabled={isUpdating}
                                  onClick={() => handleStatusChange(task.id, 'planned')}
                                  className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg text-xs font-semibold bg-white hover:bg-gray-50 text-gray-700 border border-gray-200 transition disabled:opacity-50 cursor-pointer"
                                >
                                  <RotateCcw size={14} />
                                  <span>Przywróć</span>
                                </button>
                              )}
                            </div>
                          </li>
                        );
                      })}
                    </ul>
                  </section>
                );
              })}
            </div>
          )}
        </>
      )}
    </div>
  );
}
