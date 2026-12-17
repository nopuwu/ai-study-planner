import { apiFetch } from './client';
import type {
  User,
  Subject,
  SubjectCreate,
  SubjectUpdate,
  Material,
  MaterialCreate,
  MaterialUpdate,
  MaterialUploadPayload,
  Exam,
  ExamCreate,
  ExamUpdate,
  StudyAvailability,
  StudyAvailabilityCreate,
  StudyAvailabilityUpdate,
  StudyPlan,
  StudyPlanGenerateRequest,
  StudyPlanTask,
  TaskStatus,
  Quiz,
  QuizGenerateRequest,
  QuizAnswerSubmission,
  QuizAttempt,
  QuizAttemptSummary,
} from './types';

// Użytkownik
export function getMe(): Promise<User> {
  return apiFetch<User>('/auth/me');
}

// Przedmioty
export function getSubjects(): Promise<Subject[]> {
  return apiFetch<Subject[]>('/subjects');
}

export function createSubject(data: SubjectCreate): Promise<Subject> {
  return apiFetch<Subject>('/subjects', {
    method: 'POST',
    body: JSON.stringify(data),
  });
}

export function updateSubject(id: number, data: SubjectUpdate): Promise<Subject> {
  return apiFetch<Subject>(`/subjects/${id}`, {
    method: 'PATCH',
    body: JSON.stringify(data),
  });
}

export function deleteSubject(id: number): Promise<void> {
  return apiFetch<void>(`/subjects/${id}`, {
    method: 'DELETE',
  });
}

// Materiały (zagnieżdżone pod przedmiotem)
export function getMaterials(subjectId: number): Promise<Material[]> {
  return apiFetch<Material[]>(`/subjects/${subjectId}/materials`);
}

export function createMaterial(subjectId: number, data: MaterialCreate): Promise<Material> {
  return apiFetch<Material>(`/subjects/${subjectId}/materials`, {
    method: 'POST',
    body: JSON.stringify(data),
  });
}

export function uploadSubjectMaterial(
  subjectId: number,
  payload: MaterialUploadPayload
): Promise<Material> {
  const formData = new FormData();
  formData.append('file', payload.file);
  if (payload.title && payload.title.trim()) {
    formData.append('title', payload.title.trim());
  }
  if (payload.est_minutes !== undefined && payload.est_minutes !== null) {
    formData.append('est_minutes', String(payload.est_minutes));
  }

  return apiFetch<Material>(`/subjects/${subjectId}/materials/upload`, {
    method: 'POST',
    body: formData,
  });
}

export function updateMaterial(
  subjectId: number,
  materialId: number,
  data: MaterialUpdate
): Promise<Material> {
  return apiFetch<Material>(`/subjects/${subjectId}/materials/${materialId}`, {
    method: 'PATCH',
    body: JSON.stringify(data),
  });
}

export function deleteMaterial(subjectId: number, materialId: number): Promise<void> {
  return apiFetch<void>(`/subjects/${subjectId}/materials/${materialId}`, {
    method: 'DELETE',
  });
}

// Egzaminy
export function getExams(subjectId?: number): Promise<Exam[]> {
  const query = subjectId !== undefined ? `?subject_id=${subjectId}` : '';
  return apiFetch<Exam[]>(`/exams${query}`);
}

export function createExam(data: ExamCreate): Promise<Exam> {
  return apiFetch<Exam>('/exams', {
    method: 'POST',
    body: JSON.stringify(data),
  });
}

export function updateExam(id: number, data: ExamUpdate): Promise<Exam> {
  return apiFetch<Exam>(`/exams/${id}`, {
    method: 'PATCH',
    body: JSON.stringify(data),
  });
}

export function deleteExam(id: number): Promise<void> {
  return apiFetch<void>(`/exams/${id}`, {
    method: 'DELETE',
  });
}

// Dostępność czasowa
export function getAvailability(): Promise<StudyAvailability[]> {
  return apiFetch<StudyAvailability[]>('/availability');
}

export function createAvailability(data: StudyAvailabilityCreate): Promise<StudyAvailability> {
  return apiFetch<StudyAvailability>('/availability', {
    method: 'POST',
    body: JSON.stringify(data),
  });
}

export function updateAvailability(
  id: number,
  data: StudyAvailabilityUpdate
): Promise<StudyAvailability> {
  return apiFetch<StudyAvailability>(`/availability/${id}`, {
    method: 'PATCH',
    body: JSON.stringify(data),
  });
}

export function deleteAvailability(id: number): Promise<void> {
  return apiFetch<void>(`/availability/${id}`, {
    method: 'DELETE',
  });
}

// Plany nauki i zadania
export function getPlans(): Promise<StudyPlan[]> {
  return apiFetch<StudyPlan[]>('/plans');
}

export function getPlan(planId: number): Promise<StudyPlan> {
  return apiFetch<StudyPlan>(`/plans/${planId}`);
}

export function generatePlan(data: StudyPlanGenerateRequest = {}): Promise<StudyPlan> {
  return apiFetch<StudyPlan>('/plans/generate', {
    method: 'POST',
    body: JSON.stringify(data),
  });
}

export function updateTaskStatus(taskId: number, status: TaskStatus): Promise<StudyPlanTask> {
  return apiFetch<StudyPlanTask>(`/tasks/${taskId}`, {
    method: 'PATCH',
    body: JSON.stringify({ status }),
  });
}

// Quizy i podejścia
export function getQuizzes(subjectId?: number): Promise<Quiz[]> {
  const query = subjectId !== undefined ? `?subject_id=${subjectId}` : '';
  return apiFetch<Quiz[]>(`/quizzes${query}`);
}

export function getQuiz(quizId: number): Promise<Quiz> {
  return apiFetch<Quiz>(`/quizzes/${quizId}`);
}

export function generateQuiz(data: QuizGenerateRequest): Promise<Quiz> {
  return apiFetch<Quiz>('/quizzes/generate', {
    method: 'POST',
    body: JSON.stringify(data),
  });
}

export function submitQuizAttempt(
  quizId: number,
  answers: QuizAnswerSubmission[]
): Promise<QuizAttempt> {
  return apiFetch<QuizAttempt>(`/quizzes/${quizId}/attempts`, {
    method: 'POST',
    body: JSON.stringify({ answers }),
  });
}

export function getQuizAttempts(quizId: number): Promise<QuizAttemptSummary[]> {
  return apiFetch<QuizAttemptSummary[]>(`/quizzes/${quizId}/attempts`);
}

export function getQuizAttempt(quizId: number, attemptId: number): Promise<QuizAttempt> {
  return apiFetch<QuizAttempt>(`/quizzes/${quizId}/attempts/${attemptId}`);
}
