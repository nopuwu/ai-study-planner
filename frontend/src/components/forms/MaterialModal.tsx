import React, { useState, useEffect } from 'react';
import { Link2, Upload } from 'lucide-react';
import { Modal } from '../Modal';
import type { Material, MaterialCreate, MaterialUploadPayload } from '../../api/types';

interface MaterialModalProps {
  isOpen: boolean;
  onClose: () => void;
  onSubmit: (data: MaterialCreate) => Promise<void>;
  onUpload?: (payload: MaterialUploadPayload) => Promise<void>;
  initialData?: Material | null;
  subjectName?: string;
}

type MaterialInputMode = 'upload' | 'link';

const ALLOWED_EXTENSIONS = ['.pdf', '.txt', '.md'];
const MAX_FILE_SIZE_BYTES = 10 * 1024 * 1024;

const MATERIAL_TYPES = [
  { value: 'pdf', label: 'Dokument PDF / Skrypt' },
  { value: 'notatki', label: 'Własne notatki' },
  { value: 'slajdy', label: 'Prezentacja / Slajdy' },
  { value: 'ksiazka', label: 'Podręcznik / Rozdział książki' },
  { value: 'artykul', label: 'Artykuł / Link internetowy' },
  { value: 'wideo', label: 'Nagranie wykładu / Wideo' },
  { value: 'inne', label: 'Inne' },
];

function validateSelectedFile(file: File): string | null {
  const lowerName = file.name.toLowerCase();
  const hasAllowedExtension = ALLOWED_EXTENSIONS.some((ext) => lowerName.endsWith(ext));
  if (!hasAllowedExtension) {
    return 'Nieobsługiwany format pliku. Dozwolone rozszerzenia to: .pdf, .txt, .md.';
  }
  if (file.size === 0) {
    return 'Wybrany plik jest pusty.';
  }
  if (file.size > MAX_FILE_SIZE_BYTES) {
    return 'Plik przekracza maksymalny rozmiar 10 MB.';
  }
  return null;
}

function fileStem(filename: string): string {
  const dotIndex = filename.lastIndexOf('.');
  return (dotIndex > 0 ? filename.slice(0, dotIndex) : filename).trim();
}

export function MaterialModal({
  isOpen,
  onClose,
  onSubmit,
  onUpload,
  initialData,
  subjectName,
}: MaterialModalProps) {
  const isEditing = Boolean(initialData);
  const canUpload = !isEditing && Boolean(onUpload);

  const [mode, setMode] = useState<MaterialInputMode>('upload');
  const [selectedFile, setSelectedFile] = useState<File | null>(null);
  const [title, setTitle] = useState('');
  const [type, setType] = useState('pdf');
  const [urlOrPath, setUrlOrPath] = useState('');
  const [estMinutes, setEstMinutes] = useState<string>('');
  const [error, setError] = useState('');
  const [loading, setLoading] = useState(false);

  useEffect(() => {
    if (initialData) {
      setMode('link');
      setSelectedFile(null);
      setTitle(initialData.title);
      setType(initialData.type);
      setUrlOrPath(initialData.url_or_path);
      setEstMinutes(initialData.est_minutes ? String(initialData.est_minutes) : '');
    } else {
      setMode(onUpload ? 'upload' : 'link');
      setSelectedFile(null);
      setTitle('');
      setType('pdf');
      setUrlOrPath('');
      setEstMinutes('');
    }
    setError('');
  }, [initialData, isOpen, onUpload]);

  const handleModeChange = (nextMode: MaterialInputMode) => {
    setMode(nextMode);
    setError('');
  };

  const handleFileChange = (e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0] ?? null;
    if (!file) {
      setSelectedFile(null);
      return;
    }

    const validationError = validateSelectedFile(file);
    if (validationError) {
      setSelectedFile(null);
      setError(validationError);
      e.target.value = '';
      return;
    }

    setSelectedFile(file);
    setError('');
  };

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();

    const minutesNum = estMinutes ? parseInt(estMinutes, 10) : null;
    if (estMinutes && (isNaN(minutesNum!) || minutesNum! < 1)) {
      setError('Szacowany czas musi być liczbą całkowitą większą od zera.');
      return;
    }

    if (mode === 'upload' && canUpload && onUpload) {
      if (!selectedFile) {
        setError('Wybierz plik (.pdf, .txt lub .md) do wgrania.');
        return;
      }
      const validationError = validateSelectedFile(selectedFile);
      if (validationError) {
        setError(validationError);
        return;
      }

      try {
        setLoading(true);
        setError('');
        await onUpload({
          file: selectedFile,
          title: title.trim() || undefined,
          est_minutes: minutesNum,
        });
        onClose();
      } catch (err: unknown) {
        const message =
          err instanceof Error && err.message
            ? err.message
            : 'Wystąpił błąd podczas wgrywania pliku.';
        setError(message);
      } finally {
        setLoading(false);
      }
      return;
    }

    if (!title.trim()) {
      setError('Tytuł materiału jest wymagany.');
      return;
    }
    if (!urlOrPath.trim()) {
      setError('Ścieżka do pliku lub adres URL jest wymagany.');
      return;
    }

    try {
      setLoading(true);
      setError('');
      await onSubmit({
        title: title.trim(),
        type,
        url_or_path: urlOrPath.trim(),
        est_minutes: minutesNum,
      });
      onClose();
    } catch (err: unknown) {
      const message =
        err instanceof Error && err.message
          ? err.message
          : 'Wystąpił błąd podczas zapisywania materiału.';
      setError(message);
    } finally {
      setLoading(false);
    }
  };

  const modalTitle = initialData
    ? `Edytuj materiał${subjectName ? ` (${subjectName})` : ''}`
    : `Dodaj materiał${subjectName ? ` do: ${subjectName}` : ''}`;

  const titlePlaceholder =
    mode === 'upload' && selectedFile
      ? `Domyślnie: ${fileStem(selectedFile.name)}`
      : 'np. Wykład 1: Wprowadzenie do macierzy';

  const submitLabel = loading
    ? mode === 'upload'
      ? 'Wgrywanie i przetwarzanie...'
      : 'Zapisywanie...'
    : initialData
    ? 'Zapisz zmiany'
    : mode === 'upload'
    ? 'Wgraj materiał'
    : 'Dodaj materiał';

  return (
    <Modal isOpen={isOpen} onClose={onClose} title={modalTitle}>
      <form onSubmit={handleSubmit} className="space-y-4">
        {canUpload && (
          <div className="grid grid-cols-2 gap-2 p-1 bg-gray-100 rounded-xl">
            <button
              type="button"
              onClick={() => handleModeChange('upload')}
              className={`flex items-center justify-center gap-1.5 py-2 px-3 rounded-lg text-xs font-semibold transition cursor-pointer ${
                mode === 'upload'
                  ? 'bg-white text-blue-700 shadow-2xs'
                  : 'text-gray-600 hover:text-gray-900'
              }`}
            >
              <Upload size={14} />
              <span>Wgraj plik (.pdf, .txt, .md)</span>
            </button>
            <button
              type="button"
              onClick={() => handleModeChange('link')}
              className={`flex items-center justify-center gap-1.5 py-2 px-3 rounded-lg text-xs font-semibold transition cursor-pointer ${
                mode === 'link'
                  ? 'bg-white text-blue-700 shadow-2xs'
                  : 'text-gray-600 hover:text-gray-900'
              }`}
            >
              <Link2 size={14} />
              <span>Link / ścieżka</span>
            </button>
          </div>
        )}

        {mode === 'upload' && canUpload ? (
          <div>
            <label className="block text-sm font-medium text-gray-700 mb-1">
              Plik materiału <span className="text-red-500">*</span>
            </label>
            <input
              type="file"
              accept=".pdf,.txt,.md,application/pdf,text/plain,text/markdown"
              onChange={handleFileChange}
              className="w-full text-sm text-gray-600 file:mr-4 file:py-2 file:px-4 file:rounded-lg file:border-0 file:text-xs file:font-semibold file:bg-blue-50 file:text-blue-700 hover:file:bg-blue-100 border border-gray-300 rounded-lg p-1.5 cursor-pointer"
            />
            <p className="text-xs text-gray-500 mt-1">
              Obsługiwane formaty: PDF (z warstwą tekstową), TXT, MD (UTF-8). Maksymalnie 10 MB.
            </p>
            {selectedFile && (
              <p className="text-xs text-emerald-700 font-medium mt-1">
                Wybrano: {selectedFile.name} ({(selectedFile.size / 1024).toFixed(1)} KB)
              </p>
            )}
          </div>
        ) : null}

        <div>
          <label className="block text-sm font-medium text-gray-700 mb-1">
            Tytuł materiału{' '}
            {mode === 'link' ? (
              <span className="text-red-500">*</span>
            ) : (
              <span className="text-gray-400 font-normal">(opcjonalnie)</span>
            )}
          </label>
          <input
            type="text"
            required={mode === 'link'}
            maxLength={255}
            className="w-full px-4 py-2 border border-gray-300 rounded-lg focus:ring-2 focus:ring-blue-500 focus:border-blue-500 outline-none transition"
            placeholder={titlePlaceholder}
            value={title}
            onChange={(e) => setTitle(e.target.value)}
          />
        </div>

        {mode === 'link' && (
          <>
            <div>
              <label className="block text-sm font-medium text-gray-700 mb-1">
                Typ materiału <span className="text-red-500">*</span>
              </label>
              <select
                value={type}
                onChange={(e) => setType(e.target.value)}
                className="w-full px-4 py-2 border border-gray-300 rounded-lg focus:ring-2 focus:ring-blue-500 focus:border-blue-500 outline-none bg-white transition"
              >
                {MATERIAL_TYPES.map((t) => (
                  <option key={t.value} value={t.value}>
                    {t.label}
                  </option>
                ))}
              </select>
            </div>

            <div>
              <label className="block text-sm font-medium text-gray-700 mb-1">
                Adres URL lub ścieżka do pliku <span className="text-red-500">*</span>
              </label>
              <input
                type="text"
                required
                className="w-full px-4 py-2 border border-gray-300 rounded-lg focus:ring-2 focus:ring-blue-500 focus:border-blue-500 outline-none transition"
                placeholder="np. https://dysk.pwr.edu.pl/wyklady/w1.pdf lub C:/Materialy/w1.pdf"
                value={urlOrPath}
                onChange={(e) => setUrlOrPath(e.target.value)}
              />
            </div>
          </>
        )}

        <div>
          <label className="block text-sm font-medium text-gray-700 mb-1">
            Szacowany czas nauki (w minutach, opcjonalnie)
          </label>
          <input
            type="number"
            min={1}
            step={1}
            className="w-full px-4 py-2 border border-gray-300 rounded-lg focus:ring-2 focus:ring-blue-500 focus:border-blue-500 outline-none transition"
            placeholder="np. 45 (minut)"
            value={estMinutes}
            onChange={(e) => setEstMinutes(e.target.value)}
          />
          <p className="text-xs text-gray-500 mt-1">
            Pomaga algorytmowi AI rozplanować zadania na optymalne sesje nauki.
          </p>
        </div>

        {error && (
          <div className="p-3 text-sm text-red-700 bg-red-50 border border-red-100 rounded-lg">
            {error}
          </div>
        )}

        <div className="flex justify-end gap-3 pt-3">
          <button
            type="button"
            disabled={loading}
            onClick={onClose}
            className="px-4 py-2 text-sm font-medium text-gray-700 hover:bg-gray-100 rounded-lg transition disabled:opacity-50"
          >
            Anuluj
          </button>
          <button
            type="submit"
            disabled={loading}
            className="px-5 py-2 text-sm font-medium text-white bg-blue-600 hover:bg-blue-700 rounded-lg transition disabled:opacity-50 cursor-pointer"
          >
            {submitLabel}
          </button>
        </div>
      </form>
    </Modal>
  );
}
