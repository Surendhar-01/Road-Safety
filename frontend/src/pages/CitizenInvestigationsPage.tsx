import { useCallback, useEffect, useRef, useState } from 'react'
import { useSearchParams } from 'react-router-dom'
import {
  AlertCircle,
  Camera,
  CheckCircle2,
  Clock,
  FileText,
  ImagePlus,
  MapPin,
  RefreshCw,
  Send,
  ShieldAlert,
  ShieldCheck,
  Trash2,
  X,
} from 'lucide-react'
import { useAuth } from '../hooks/useAuth'
import { supabase } from '../services/supabase'
import { getErrorMessage } from '../services/api'
import {
  getEvidenceRequest,
  getEvidenceRequests,
  getInvestigation,
  getInvestigations,
  submitEvidence,
} from '../services/risks'
import type {
  EvidenceRequest,
  EvidenceRequestListResponse,
  EvidenceSubmission,
  Investigation,
  InvestigationDetailResponse,
  InvestigationListResponse,
} from '../types/risks'
import { DEFAULT_RISK_LABELS } from '../types/risks'
import { EmptyState } from '../components/EmptyState'
import { ErrorState } from '../components/ErrorState'
import { Loading } from '../components/Loading'
import { LocationMap } from '../components/LocationMap'
import {
  InvestigationStatusBadge,
  PriorityBadge,
  RiskDiscoveryDisclaimer,
  SubmissionStatusBadge,
} from '../components/risks/RiskUi'
import { formatDateTime } from '../utils/ai'

interface PhotoSelection {
  file: File
  preview: string
}

const ACCEPTED_PHOTO_TYPES: Record<string, string> = {
  'image/jpeg': 'jpg',
  'image/png': 'png',
  'image/webp': 'webp',
}

function hasUsableCoordinates(latitude: number | null, longitude: number | null): boolean {
  return (
    latitude != null &&
    longitude != null &&
    Number.isFinite(latitude) &&
    Number.isFinite(longitude) &&
    !(latitude === 0 && longitude === 0)
  )
}

// ---------------------------------------------------------------------------
// Evidence request detail + contribution form
// ---------------------------------------------------------------------------
function EvidenceRequestModal({
  requestId,
  token,
  userId,
  onClose,
  onSubmitted,
}: {
  requestId: string
  token: string
  userId: string
  onClose: () => void
  onSubmitted: () => void
}) {
  const [request, setRequest] = useState<EvidenceRequest | null>(null)
  const [loading, setLoading] = useState(true)
  const [loadError, setLoadError] = useState('')
  const [reloadKey, setReloadKey] = useState(0)
  const [observation, setObservation] = useState('')
  const [photo, setPhoto] = useState<PhotoSelection | null>(null)
  const [consent, setConsent] = useState(false)
  const [formError, setFormError] = useState('')
  const [notice, setNotice] = useState('')
  const [submitting, setSubmitting] = useState(false)
  const fileInputRef = useRef<HTMLInputElement>(null)
  const photoRef = useRef<PhotoSelection | null>(null)

  useEffect(() => {
    photoRef.current = photo
  }, [photo])

  useEffect(
    () => () => {
      if (photoRef.current) URL.revokeObjectURL(photoRef.current.preview)
    },
    [],
  )

  useEffect(() => {
    let cancelled = false
    setLoading(true)
    setLoadError('')
    getEvidenceRequest(token, requestId)
      .then((result) => {
        if (cancelled) return
        setRequest(result.evidence_request)
      })
      .catch((requestError: unknown) => {
        if (cancelled) return
        setRequest(null)
        setLoadError(getErrorMessage(requestError, 'Could not load this evidence request.'))
      })
      .finally(() => {
        if (!cancelled) setLoading(false)
      })
    return () => {
      cancelled = true
    }
  }, [token, requestId, reloadKey])

  useEffect(() => {
    setObservation('')
    setConsent(false)
    setFormError('')
    setNotice('')
    setPhoto((current) => {
      if (current) URL.revokeObjectURL(current.preview)
      return null
    })
    if (fileInputRef.current) fileInputRef.current.value = ''
  }, [requestId])

  useEffect(() => {
    const handler = (event: KeyboardEvent) => {
      if (event.key === 'Escape') onClose()
    }
    window.addEventListener('keydown', handler)
    return () => window.removeEventListener('keydown', handler)
  }, [onClose])

  const selectPhoto = (files: FileList | null) => {
    if (!files || files.length === 0) return
    const file = files[0]
    setFormError('')
    if (!ACCEPTED_PHOTO_TYPES[file.type]) {
      setFormError('Only JPG, PNG, or WEBP photos are supported.')
      if (fileInputRef.current) fileInputRef.current.value = ''
      return
    }
    if (file.size > 10 * 1024 * 1024) {
      setFormError('The photo must be 10 MB or smaller.')
      if (fileInputRef.current) fileInputRef.current.value = ''
      return
    }
    const next = { file, preview: URL.createObjectURL(file) }
    setPhoto((current) => {
      if (current) URL.revokeObjectURL(current.preview)
      return next
    })
  }

  const removePhoto = () => {
    setPhoto((current) => {
      if (current) URL.revokeObjectURL(current.preview)
      return null
    })
    if (fileInputRef.current) fileInputRef.current.value = ''
  }

  const submit = async (event: React.FormEvent) => {
    event.preventDefault()
    setFormError('')
    setNotice('')
    if (!request) return
    const open = request.request_status === 'open' && !request.is_expired
    if (!open) {
      setFormError('This evidence request is no longer accepting submissions.')
      return
    }
    const trimmedObservation = observation.trim()
    if (!trimmedObservation && !photo) {
      setFormError('Add a short observation or an optional photo before submitting.')
      return
    }
    if (trimmedObservation.length > 2000) {
      setFormError('Keep your observation to 2000 characters or fewer.')
      return
    }
    if (!consent) {
      setFormError('Please confirm your consent before submitting this voluntary contribution.')
      return
    }
    if (submitting) return

    setSubmitting(true)
    let uploadedPath: string | null = null
    try {
      let fileType: string | undefined
      let storagePath: string | undefined
      if (photo) {
        if (!supabase) throw new Error('Storage is unavailable right now. Please try again later.')
        const extension = ACCEPTED_PHOTO_TYPES[photo.file.type]
        if (!extension) throw new Error('Only JPG, PNG, or WEBP photos are supported.')
        storagePath = `${userId}/evidence-requests/${requestId}/${crypto.randomUUID()}.${extension}`
        const { error: uploadError } = await supabase.storage
          .from('roadsage-evidence')
          .upload(storagePath, photo.file, {
            cacheControl: '3600',
            upsert: false,
            contentType: photo.file.type,
          })
        if (uploadError) throw new Error(`Photo upload failed: ${uploadError.message}`)
        uploadedPath = storagePath
        fileType = extension
      }

      await submitEvidence(token, requestId, {
        observation: trimmedObservation || undefined,
        file_type: fileType,
        storage_path: storagePath,
        consent_given: true,
      })

      setObservation('')
      setConsent(false)
      removePhoto()
      setNotice(
        'Your contribution was submitted for authority review. Your original reports were not modified.',
      )
      setReloadKey((value) => value + 1)
      onSubmitted()
    } catch (requestError: unknown) {
      if (uploadedPath && supabase) {
        await supabase.storage.from('roadsage-evidence').remove([uploadedPath])
      }
      setFormError(
        getErrorMessage(
          requestError,
          'Could not submit your contribution. Please check your connection and try again.',
        ),
      )
    } finally {
      setSubmitting(false)
    }
  }

  const usableCoords = request
    ? hasUsableCoordinates(request.target_area_latitude, request.target_area_longitude)
    : false
  const isOpen = Boolean(
    request && request.request_status === 'open' && !request.is_expired,
  )
  const mySubmissions: EvidenceSubmission[] = request?.my_submissions ?? []

  return (
    <div
      className="fixed inset-0 z-[100] flex items-start justify-center overflow-y-auto bg-slate-950/50 p-2 sm:p-6"
      role="dialog"
      aria-modal="true"
      aria-label="Evidence request details"
      onClick={(event) => {
        if (event.target === event.currentTarget) onClose()
      }}
    >
      <div className="my-2 w-full max-w-3xl rounded-2xl border border-slate-200 bg-white shadow-xl sm:my-4">
        <div className="sticky top-0 z-10 flex items-start justify-between gap-3 rounded-t-2xl border-b border-slate-200 bg-white px-4 py-4 sm:px-5">
          <div className="min-w-0">
            <p className="text-xs font-semibold uppercase tracking-wide text-slate-500">
              Voluntary evidence request
            </p>
            <h2 className="mt-0.5 break-words text-lg font-bold text-slate-950">
              {request?.requested_evidence_type_label || 'Loading request...'}
            </h2>
            {request?.investigation_title && (
              <p className="mt-0.5 text-xs text-slate-500">{request.investigation_title}</p>
            )}
          </div>
          <button
            type="button"
            onClick={onClose}
            aria-label="Close evidence request details"
            className="flex min-h-11 min-w-11 shrink-0 items-center justify-center rounded-xl border border-slate-200 text-slate-600 hover:bg-slate-50"
          >
            <X size={18} />
          </button>
        </div>

        <div className="space-y-4 p-4 sm:p-5">
          {loading && !request && <Loading label="Loading evidence request..." />}
          {loadError && (
            <div className="space-y-3">
              <ErrorState message={loadError} />
              <p className="text-xs text-slate-500">
                Expired or fulfilled requests are no longer available for contributions.
              </p>
              <button
                type="button"
                onClick={onClose}
                className="inline-flex min-h-11 items-center justify-center rounded-xl border border-slate-300 px-4 text-sm font-semibold text-slate-700 hover:bg-slate-50"
              >
                Close
              </button>
            </div>
          )}

          {request && (
            <>
              <div className="flex flex-wrap items-center gap-2">
                <span
                  className={`inline-flex items-center rounded-full border px-2.5 py-1 text-xs font-semibold capitalize ${
                    isOpen
                      ? 'border-blue-200 bg-blue-50 text-blue-700'
                      : 'border-slate-200 bg-slate-100 text-slate-500'
                  }`}
                >
                  {request.is_expired ? 'Expired' : request.request_status}
                </span>
                <span className="inline-flex items-center gap-1 rounded-full border border-slate-200 bg-slate-50 px-2.5 py-1 text-xs text-slate-600">
                  <Clock size={12} aria-hidden="true" /> Expires {formatDateTime(request.expires_at)}
                </span>
                <span className="text-xs text-slate-500">
                  {request.submission_count} contribution
                  {request.submission_count === 1 ? '' : 's'} so far
                </span>
              </div>

              {!isOpen && (
                <p className="rounded-xl border border-amber-200 bg-amber-50 p-3 text-sm text-amber-900">
                  This evidence request is no longer accepting contributions. You can still review
                  your previous submission statuses below.
                </p>
              )}

              {notice && (
                <p
                  className="flex items-start gap-2 rounded-xl border border-emerald-200 bg-emerald-50 p-3 text-sm font-medium text-emerald-800"
                  role="status"
                >
                  <CheckCircle2 size={16} className="mt-0.5 shrink-0" aria-hidden="true" /> {notice}
                </p>
              )}

              <section className="rounded-2xl border border-slate-200 p-4">
                <h3 className="text-sm font-bold text-slate-900">What the authority is asking for</h3>
                <p className="mt-1 whitespace-pre-wrap text-sm leading-6 text-slate-700">
                  {request.request_description}
                </p>
                <div className="mt-3 flex flex-wrap gap-2 text-xs text-slate-600">
                  {request.target_area_label && (
                    <span className="inline-flex items-center gap-1 rounded-full border border-slate-200 bg-slate-50 px-2.5 py-1">
                      <MapPin size={12} aria-hidden="true" /> {request.target_area_label}
                    </span>
                  )}
                  <span className="rounded-full border border-slate-200 bg-slate-50 px-2.5 py-1">
                    Published {formatDateTime(request.published_at || request.created_at)}
                  </span>
                </div>
              </section>

              <section className="rounded-2xl border border-slate-200 p-4" aria-label="Approximate target area map">
                <h3 className="flex items-center gap-2 text-sm font-bold text-slate-900">
                  <MapPin size={15} className="text-blue-600" aria-hidden="true" /> Approximate target
                  area
                </h3>
                <p className="mt-1 text-xs text-slate-500">
                  This is an approximate area only (coordinates rounded). It does not reveal exact
                  report locations or other citizens&apos; information.
                </p>
                {usableCoords && request.target_area_latitude != null && request.target_area_longitude != null ? (
                  <div className="mt-3 space-y-2">
                    <LocationMap
                      latitude={request.target_area_latitude}
                      longitude={request.target_area_longitude}
                      height={240}
                    />
                    <p className="text-xs text-slate-500">
                      Approximate coordinates: {request.target_area_latitude.toFixed(3)},{' '}
                      {request.target_area_longitude.toFixed(3)}
                    </p>
                  </div>
                ) : (
                  <p className="mt-2 rounded-xl border border-dashed border-slate-300 bg-slate-50 p-3 text-xs text-slate-500">
                    An approximate map point is not available for this request
                    {request.target_area_label ? ` (${request.target_area_label})` : ''}.
                  </p>
                )}
              </section>

              {mySubmissions.length > 0 && (
                <section className="rounded-2xl border border-slate-200 p-4">
                  <h3 className="text-sm font-bold text-slate-900">Your contribution status</h3>
                  <div className="mt-2 space-y-2">
                    {mySubmissions.map((submission) => (
                      <article
                        key={submission.id}
                        className="rounded-xl border border-slate-100 bg-slate-50 p-3"
                      >
                        <div className="flex flex-wrap items-start justify-between gap-2">
                          <p className="text-xs font-semibold text-slate-800">
                            Submitted {formatDateTime(submission.created_at)}
                          </p>
                          <SubmissionStatusBadge status={submission.status} />
                        </div>
                        {submission.observation && (
                          <p className="mt-1 whitespace-pre-wrap text-sm text-slate-700">
                            {submission.observation}
                          </p>
                        )}
                        <p className="mt-1 text-xs text-slate-500">
                          {submission.has_photo
                            ? `Photo attached${submission.file_type ? ` (${submission.file_type})` : ''}`
                            : 'Observation only (no photo)'}
                        </p>
                        {submission.review_notes && (
                          <p className="mt-1 rounded-lg bg-white p-2 text-xs text-slate-600">
                            <strong>Authority note:</strong> {submission.review_notes}
                          </p>
                        )}
                        {submission.status === 'submitted' && (
                          <p className="mt-1 text-xs text-slate-500">
                            Waiting for an authority officer to review your contribution.
                          </p>
                        )}
                      </article>
                    ))}
                  </div>
                </section>
              )}

              {isOpen && (
                <section className="rounded-2xl border border-blue-200 bg-blue-50/30 p-4" aria-label="Contribute additional evidence">
                  <h3 className="flex items-center gap-2 text-sm font-bold text-slate-900">
                    <Camera size={16} className="text-blue-600" aria-hidden="true" /> Contribute
                    additional evidence (optional)
                  </h3>
                  <p className="mt-1 text-xs text-slate-600">
                    Sharing is voluntary. Provide only what you personally observed. Your original
                    complaint reports are never modified by this contribution.
                  </p>
                  <form onSubmit={submit} className="mt-3 space-y-3">
                    {formError && (
                      <p
                        className="flex items-start gap-1.5 rounded-lg border border-red-200 bg-red-50 p-2 text-xs font-medium text-red-700"
                        role="alert"
                      >
                        <AlertCircle size={14} className="mt-0.5 shrink-0" aria-hidden="true" />{' '}
                        {formError}
                      </p>
                    )}
                    <label className="block text-xs font-semibold text-slate-700">
                      Short observation (max 2000 characters)
                      <textarea
                        rows={4}
                        maxLength={2000}
                        value={observation}
                        onChange={(event) => setObservation(event.target.value)}
                        placeholder="Describe what you observed in this area, for example visibility, road layout or road-user behaviour."
                        className="mt-1 w-full rounded-xl border border-slate-300 bg-white px-3 py-2 text-sm font-normal"
                      />
                    </label>
                    <p className="text-right text-[11px] text-slate-400">
                      {observation.length}/2000
                    </p>

                    <div className="rounded-xl border border-slate-200 bg-white p-3">
                      <p className="text-xs font-semibold text-slate-700">Optional photo</p>
                      <p className="mt-0.5 text-[11px] text-slate-500">
                        JPG, PNG or WEBP, up to 10 MB. Stored privately in secure evidence storage.
                      </p>
                      <input
                        ref={fileInputRef}
                        type="file"
                        accept="image/jpeg,image/png,image/webp"
                        className="sr-only"
                        aria-label="Attach an optional photo"
                        onChange={(event) => selectPhoto(event.target.files)}
                      />
                      {photo ? (
                        <div className="mt-2 flex flex-wrap items-start gap-3">
                          <img
                            src={photo.preview}
                            alt="Selected contribution preview"
                            className="h-24 w-24 rounded-xl border border-slate-200 object-cover"
                          />
                          <div className="min-w-0 flex-1">
                            <p className="truncate text-xs font-medium text-slate-700">
                              {photo.file.name}
                            </p>
                            <p className="text-[11px] text-slate-500">
                              {(photo.file.size / (1024 * 1024)).toFixed(2)} MB · {photo.file.type}
                            </p>
                            <button
                              type="button"
                              onClick={removePhoto}
                              className="mt-2 inline-flex min-h-10 items-center gap-1.5 rounded-lg border border-red-200 px-3 text-xs font-semibold text-red-700 hover:bg-red-50"
                            >
                              <Trash2 size={13} aria-hidden="true" /> Remove photo
                            </button>
                          </div>
                        </div>
                      ) : (
                        <button
                          type="button"
                          onClick={() => fileInputRef.current?.click()}
                          className="mt-2 inline-flex min-h-11 items-center gap-2 rounded-xl border border-slate-300 px-3 text-sm font-semibold text-slate-700 hover:bg-slate-50"
                        >
                          <ImagePlus size={15} aria-hidden="true" /> Choose a photo
                        </button>
                      )}
                    </div>

                    <label className="flex items-start gap-2 rounded-xl border border-slate-200 bg-white p-3 text-xs leading-5 text-slate-700">
                      <input
                        type="checkbox"
                        checked={consent}
                        onChange={(event) => setConsent(event.target.checked)}
                        className="mt-0.5 h-4 w-4 shrink-0 rounded border-slate-300"
                      />
                      <span>
                        I consent to RoadSage storing this voluntary observation and optional photo and
                        sharing them with authorised authority officers reviewing this request. I
                        understand I can choose not to contribute, and that my original complaints are
                        not changed.
                      </span>
                    </label>

                    <button
                      type="submit"
                      disabled={submitting}
                      className="inline-flex min-h-12 w-full items-center justify-center gap-2 rounded-xl bg-blue-600 px-4 text-sm font-semibold text-white hover:bg-blue-700 disabled:cursor-not-allowed disabled:opacity-60 sm:w-auto"
                    >
                      <Send size={16} aria-hidden="true" />
                      {submitting ? 'Submitting contribution...' : 'Submit contribution'}
                    </button>
                    <p className="text-[11px] text-slate-500">
                      Do not include personal information about other people or anything that could
                      identify them. Only authorised authority officers can view your uploaded file.
                    </p>
                  </form>
                </section>
              )}
            </>
          )}
        </div>
      </div>
    </div>
  )
}

// ---------------------------------------------------------------------------
// Citizen investigation detail modal
// ---------------------------------------------------------------------------
function InvestigationDetailModal({
  investigationId,
  token,
  onClose,
  onOpenRequest,
}: {
  investigationId: string
  token: string
  onClose: () => void
  onOpenRequest: (requestId: string) => void
}) {
  const [detail, setDetail] = useState<InvestigationDetailResponse | null>(null)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState('')

  useEffect(() => {
    let cancelled = false
    setLoading(true)
    setError('')
    getInvestigation(token, investigationId)
      .then((result) => {
        if (cancelled) return
        setDetail(result)
      })
      .catch((requestError: unknown) => {
        if (cancelled) return
        setError(getErrorMessage(requestError, 'Could not load this investigation.'))
      })
      .finally(() => {
        if (!cancelled) setLoading(false)
      })
    return () => {
      cancelled = true
    }
  }, [token, investigationId])

  useEffect(() => {
    const handler = (event: KeyboardEvent) => {
      if (event.key === 'Escape') onClose()
    }
    window.addEventListener('keydown', handler)
    return () => window.removeEventListener('keydown', handler)
  }, [onClose])

  const investigation = detail?.investigation
  const labels = detail?.labels ?? DEFAULT_RISK_LABELS

  return (
    <div
      className="fixed inset-0 z-[100] flex items-start justify-center overflow-y-auto bg-slate-950/50 p-2 sm:p-6"
      role="dialog"
      aria-modal="true"
      aria-label="Investigation details"
      onClick={(event) => {
        if (event.target === event.currentTarget) onClose()
      }}
    >
      <div className="my-2 w-full max-w-3xl rounded-2xl border border-slate-200 bg-white shadow-xl sm:my-4">
        <div className="sticky top-0 z-10 flex items-start justify-between gap-3 rounded-t-2xl border-b border-slate-200 bg-white px-4 py-4 sm:px-5">
          <div className="min-w-0">
            <p className="text-xs font-semibold uppercase tracking-wide text-slate-500">
              Related investigation
            </p>
            <h2 className="mt-0.5 break-words text-lg font-bold text-slate-950">
              {investigation?.title || 'Loading investigation...'}
            </h2>
            {investigation && (
              <div className="mt-1.5 flex flex-wrap items-center gap-2">
                <InvestigationStatusBadge status={investigation.investigation_status} />
                <PriorityBadge priority={investigation.priority} />
              </div>
            )}
          </div>
          <button
            type="button"
            onClick={onClose}
            aria-label="Close investigation details"
            className="flex min-h-11 min-w-11 shrink-0 items-center justify-center rounded-xl border border-slate-200 text-slate-600 hover:bg-slate-50"
          >
            <X size={18} />
          </button>
        </div>

        <div className="space-y-4 p-4 sm:p-5">
          {loading && !detail && <Loading label="Loading investigation..." />}
          {error && <ErrorState message={error} />}
          {detail && investigation && (
            <>
              <RiskDiscoveryDisclaimer labels={labels} />

              <section className="rounded-2xl border border-slate-200 p-4">
                <dl className="grid gap-2 text-xs text-slate-600 sm:grid-cols-2">
                  <div className="rounded-lg bg-slate-50 p-2">
                    <dt className="text-slate-500">Status</dt>
                    <dd className="mt-0.5 font-medium text-slate-800">
                      {investigation.investigation_status_label}
                    </dd>
                  </div>
                  <div className="rounded-lg bg-slate-50 p-2">
                    <dt className="text-slate-500">Priority</dt>
                    <dd className="mt-0.5 font-medium text-slate-800">{investigation.priority}</dd>
                  </div>
                  <div className="rounded-lg bg-slate-50 p-2">
                    <dt className="text-slate-500">Opened</dt>
                    <dd className="mt-0.5 font-medium text-slate-800">
                      {formatDateTime(investigation.created_at)}
                    </dd>
                  </div>
                  <div className="rounded-lg bg-slate-50 p-2">
                    <dt className="text-slate-500">Last updated</dt>
                    <dd className="mt-0.5 font-medium text-slate-800">
                      {formatDateTime(investigation.updated_at)}
                    </dd>
                  </div>
                </dl>
                {investigation.completed_at && (
                  <p className="mt-2 text-xs text-slate-500">
                    Completed {formatDateTime(investigation.completed_at)}
                  </p>
                )}
              </section>

              <section className="rounded-2xl border border-slate-200 p-4">
                <h3 className="flex items-center gap-2 text-sm font-bold text-slate-900">
                  <ShieldCheck size={16} className="text-emerald-600" aria-hidden="true" /> Authority
                  outcome
                </h3>
                {investigation.investigation_status === 'completed' ? (
                  <div className="mt-2 rounded-xl border border-emerald-200 bg-emerald-50 p-3 text-sm text-emerald-900">
                    <p className="text-xs font-semibold uppercase tracking-wide text-emerald-700">
                      Recorded conclusion
                    </p>
                    <p className="mt-1 whitespace-pre-wrap leading-6">
                      {investigation.conclusion || 'No conclusion text was recorded.'}
                    </p>
                  </div>
                ) : (
                  <p className="mt-2 rounded-xl border border-slate-100 bg-slate-50 p-3 text-sm text-slate-500">
                    This investigation is not completed yet.{' '}
                    {investigation.investigation_status === 'rejected'
                      ? 'The proposal was not taken forward by the authority.'
                      : 'You will receive a notification when the authority completes it and records a conclusion.'}
                  </p>
                )}
              </section>

              <section className="rounded-2xl border border-slate-200 p-4">
                <h3 className="flex items-center gap-2 text-sm font-bold text-slate-900">
                  <Camera size={16} className="text-blue-600" aria-hidden="true" /> Active evidence
                  requests for this investigation
                </h3>
                {detail.evidence_requests.length === 0 ? (
                  <p className="mt-2 rounded-xl border border-dashed border-slate-300 bg-slate-50 p-3 text-sm text-slate-500">
                    There are no active evidence requests for this investigation right now.
                  </p>
                ) : (
                  <div className="mt-2 space-y-2">
                    {detail.evidence_requests.map((request) => (
                      <article
                        key={request.id}
                        className="rounded-xl border border-slate-200 bg-slate-50 p-3"
                      >
                        <div className="flex flex-wrap items-start justify-between gap-2">
                          <p className="text-sm font-semibold text-slate-900">
                            {request.requested_evidence_type_label}
                          </p>
                          <span className="text-xs text-slate-500">
                            Expires {formatDateTime(request.expires_at)}
                          </span>
                        </div>
                        <p className="mt-1 whitespace-pre-wrap text-sm text-slate-700">
                          {request.request_description}
                        </p>
                        <button
                          type="button"
                          onClick={() => onOpenRequest(request.id)}
                          className="mt-2 inline-flex min-h-10 items-center gap-1.5 rounded-lg border border-blue-200 bg-white px-3 text-xs font-semibold text-blue-700 hover:bg-blue-50"
                        >
                          <Camera size={13} aria-hidden="true" /> Open request &amp; contribute
                        </button>
                      </article>
                    ))}
                  </div>
                )}
              </section>
            </>
          )}
        </div>
      </div>
    </div>
  )
}

// ---------------------------------------------------------------------------
// Page
// ---------------------------------------------------------------------------
export function CitizenInvestigationsPage() {
  const { session } = useAuth()
  const token = session?.access_token
  const userId = session?.user.id
  const [searchParams, setSearchParams] = useSearchParams()
  const requestParam = searchParams.get('request')
  const focusParam = searchParams.get('focus')

  const [requestsData, setRequestsData] = useState<EvidenceRequestListResponse | null>(null)
  const [requestsLoading, setRequestsLoading] = useState(true)
  const [requestsError, setRequestsError] = useState('')
  const [investigationsData, setInvestigationsData] = useState<InvestigationListResponse | null>(null)
  const [investigationsLoading, setInvestigationsLoading] = useState(true)
  const [investigationsError, setInvestigationsError] = useState('')
  const [refreshKey, setRefreshKey] = useState(0)
  const [selectedRequestId, setSelectedRequestId] = useState<string | null>(requestParam)
  const [selectedInvestigationId, setSelectedInvestigationId] = useState<string | null>(focusParam)

  useEffect(() => {
    if (requestParam) {
      setSelectedRequestId(requestParam)
      setSelectedInvestigationId(null)
    }
  }, [requestParam])

  useEffect(() => {
    if (focusParam) {
      setSelectedInvestigationId(focusParam)
      setSelectedRequestId(null)
    }
  }, [focusParam])

  useEffect(() => {
    if (!token) return
    let cancelled = false
    setRequestsLoading(true)
    getEvidenceRequests(token, { limit: 100 })
      .then((result) => {
        if (cancelled) return
        setRequestsData(result)
        setRequestsError('')
      })
      .catch((requestError: unknown) => {
        if (cancelled) return
        setRequestsError(getErrorMessage(requestError, 'Could not load active evidence requests.'))
      })
      .finally(() => {
        if (!cancelled) setRequestsLoading(false)
      })
    return () => {
      cancelled = true
    }
  }, [token, refreshKey])

  useEffect(() => {
    if (!token) return
    let cancelled = false
    setInvestigationsLoading(true)
    getInvestigations(token, { limit: 100 })
      .then((result) => {
        if (cancelled) return
        setInvestigationsData(result)
        setInvestigationsError('')
      })
      .catch((requestError: unknown) => {
        if (cancelled) return
        setInvestigationsError(
          getErrorMessage(requestError, 'Could not load investigations linked to your reports.'),
        )
      })
      .finally(() => {
        if (!cancelled) setInvestigationsLoading(false)
      })
    return () => {
      cancelled = true
    }
  }, [token, refreshKey])

  const setRouteParams = useCallback(
    (key: 'request' | 'focus' | null, id: string | null) => {
      const next = new URLSearchParams(searchParams)
      next.delete('request')
      next.delete('focus')
      if (key && id) next.set(key, id)
      setSearchParams(next, { replace: true })
    },
    [searchParams, setSearchParams],
  )

  const openRequest = useCallback(
    (id: string) => {
      setSelectedInvestigationId(null)
      setSelectedRequestId(id)
      setRouteParams('request', id)
    },
    [setRouteParams],
  )

  const closeRequest = useCallback(() => {
    setSelectedRequestId(null)
    setRouteParams(null, null)
  }, [setRouteParams])

  const openInvestigation = useCallback(
    (id: string) => {
      setSelectedRequestId(null)
      setSelectedInvestigationId(id)
      setRouteParams('focus', id)
    },
    [setRouteParams],
  )

  const closeInvestigation = useCallback(() => {
    setSelectedInvestigationId(null)
    setRouteParams(null, null)
  }, [setRouteParams])

  const openRequestFromInvestigation = useCallback(
    (requestId: string) => {
      setSelectedInvestigationId(null)
      setSelectedRequestId(requestId)
      setRouteParams('request', requestId)
    },
    [setRouteParams],
  )

  const requests = requestsData?.evidence_requests ?? []
  const investigations: Investigation[] = investigationsData?.investigations ?? []
  const labels = requestsData?.labels ?? investigationsData?.labels ?? DEFAULT_RISK_LABELS

  return (
    <div className="space-y-5">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <p className="text-sm text-slate-500">Citizen</p>
          <h1 className="mt-1 flex items-center gap-2 text-2xl font-bold text-slate-950">
            <ShieldAlert size={24} className="text-blue-600" aria-hidden="true" /> Investigations
            &amp; evidence requests
          </h1>
          <p className="mt-1 max-w-3xl text-sm text-slate-500">
            See authority investigations linked to your reports, view active requests for optional
            additional evidence, and track the status of contributions you choose to submit.
          </p>
        </div>
        <button
          type="button"
          onClick={() => setRefreshKey((value) => value + 1)}
          className="inline-flex min-h-11 items-center gap-2 rounded-xl border border-slate-200 bg-white px-3 text-sm font-medium text-slate-600 hover:bg-slate-50"
        >
          <RefreshCw
            size={15}
            className={requestsLoading || investigationsLoading ? 'animate-spin' : ''}
            aria-hidden="true"
          />{' '}
          Refresh
        </button>
      </div>

      <p className="flex items-start gap-2 rounded-xl border border-blue-200 bg-blue-50 p-3 text-xs leading-5 text-blue-900">
        <ShieldCheck size={15} className="mt-0.5 shrink-0" aria-hidden="true" />
        <span>
          <strong>Your privacy:</strong> only investigations related to your own reports are visible in
          this section, and active evidence requests show approximate target areas only. Other
          citizens&apos; reports and identities are never shown. Contributing additional evidence is
          always optional and never modifies your original complaints.
        </span>
      </p>

      <RiskDiscoveryDisclaimer labels={labels} />

      <section aria-label="Active evidence requests" className="space-y-3">
        <div className="flex flex-wrap items-end justify-between gap-2">
          <div>
            <h2 className="flex items-center gap-2 text-lg font-bold text-slate-950">
              <Camera size={19} className="text-blue-600" aria-hidden="true" /> Active evidence requests
            </h2>
            <p className="mt-0.5 text-xs text-slate-500">
              Published by authorised authority officers. Expired requests stop accepting submissions
              automatically.
            </p>
          </div>
          <span className="rounded-full border border-slate-200 bg-white px-2.5 py-1 text-xs text-slate-600">
            {requestsLoading ? 'Loading...' : `${requests.length} active`}
          </span>
        </div>

        {requestsError && <ErrorState message={requestsError} />}

        {requestsLoading && !requestsData ? (
          <Loading label="Loading active evidence requests..." />
        ) : requests.length === 0 ? (
          <EmptyState
            icon={Camera}
            title="No active evidence requests"
            description="When an authority publishes a request for additional evidence on an active investigation, it will appear here. You can choose whether to contribute."
          />
        ) : (
          <div className="grid gap-3 lg:grid-cols-2">
            {requests.map((request) => {
              const usableCoords = hasUsableCoordinates(
                request.target_area_latitude,
                request.target_area_longitude,
              )
              const mySubmissions = request.my_submissions ?? []
              return (
                <article
                  key={request.id}
                  className="flex flex-col rounded-2xl border border-slate-200 bg-white p-4"
                >
                  <div className="flex flex-wrap items-start justify-between gap-2">
                    <div className="min-w-0">
                      <h3 className="font-bold text-slate-900">
                        {request.requested_evidence_type_label}
                      </h3>
                      {request.investigation_title && (
                        <p className="mt-0.5 text-xs text-slate-500">
                          Investigation: {request.investigation_title}
                        </p>
                      )}
                    </div>
                    <span className="inline-flex items-center gap-1 rounded-full border border-blue-200 bg-blue-50 px-2.5 py-1 text-xs font-semibold capitalize text-blue-700">
                      <Clock size={12} aria-hidden="true" /> {request.request_status}
                    </span>
                  </div>
                  <p className="mt-2 line-clamp-4 whitespace-pre-wrap text-sm leading-6 text-slate-700">
                    {request.request_description}
                  </p>
                  <div className="mt-2 flex flex-wrap gap-2 text-xs text-slate-600">
                    {request.target_area_label && (
                      <span className="inline-flex items-center gap-1 rounded-full border border-slate-200 bg-slate-50 px-2.5 py-1">
                        <MapPin size={12} aria-hidden="true" /> {request.target_area_label}
                      </span>
                    )}
                    {usableCoords && request.target_area_latitude != null && (
                      <span className="rounded-full border border-slate-200 bg-slate-50 px-2.5 py-1">
                        Approx. {request.target_area_latitude.toFixed(2)},{' '}
                        {request.target_area_longitude?.toFixed(2)}
                      </span>
                    )}
                    <span className="rounded-full border border-slate-200 bg-slate-50 px-2.5 py-1">
                      Expires {formatDateTime(request.expires_at)}
                    </span>
                  </div>
                  {mySubmissions.length > 0 && (
                    <div className="mt-2 flex flex-wrap items-center gap-2 text-xs text-slate-600">
                      <span>Your contributions:</span>
                      {mySubmissions.map((submission) => (
                        <SubmissionStatusBadge key={submission.id} status={submission.status} />
                      ))}
                    </div>
                  )}
                  <button
                    type="button"
                    onClick={() => openRequest(request.id)}
                    className="mt-3 inline-flex min-h-11 w-full items-center justify-center gap-2 rounded-xl bg-blue-600 px-4 text-sm font-semibold text-white hover:bg-blue-700"
                  >
                    <Camera size={15} aria-hidden="true" /> View request &amp; contribute
                  </button>
                </article>
              )
            })}
          </div>
        )}
      </section>

      <section aria-label="Investigations related to your reports" className="space-y-3">
        <div className="flex flex-wrap items-end justify-between gap-2">
          <div>
            <h2 className="flex items-center gap-2 text-lg font-bold text-slate-950">
              <FileText size={19} className="text-violet-600" aria-hidden="true" /> Investigations
              related to your reports
            </h2>
            <p className="mt-0.5 text-xs text-slate-500">
              Authority-visible investigation status for groups that include one of your complaints.
              Only authority-recorded conclusions are shown as outcomes.
            </p>
          </div>
          <span className="rounded-full border border-slate-200 bg-white px-2.5 py-1 text-xs text-slate-600">
            {investigationsLoading ? 'Loading...' : `${investigations.length} investigation${investigations.length === 1 ? '' : 's'}`}
          </span>
        </div>

        {investigationsError && <ErrorState message={investigationsError} />}

        {investigationsLoading && !investigationsData ? (
          <Loading label="Loading linked investigations..." />
        ) : investigations.length === 0 ? (
          <EmptyState
            icon={FileText}
            title="No investigations yet"
            description="If a preliminary risk discovery linked to your reports is approved by an authority for investigation, it will appear here with status updates and any recorded conclusion."
          />
        ) : (
          <div className="space-y-3">
            {investigations.map((item) => (
              <article
                key={item.id}
                className="rounded-2xl border border-slate-200 bg-white p-4"
              >
                <div className="flex flex-wrap items-start justify-between gap-2">
                  <div className="min-w-0">
                    <h3 className="font-bold text-slate-900">{item.title}</h3>
                    <div className="mt-1.5 flex flex-wrap items-center gap-2">
                      <InvestigationStatusBadge status={item.investigation_status} />
                      <PriorityBadge priority={item.priority} />
                      <span className="text-xs text-slate-500">
                        Updated {formatDateTime(item.updated_at)}
                      </span>
                    </div>
                  </div>
                  <button
                    type="button"
                    onClick={() => openInvestigation(item.id)}
                    className="inline-flex min-h-10 items-center gap-1.5 rounded-xl border border-violet-200 bg-violet-50 px-3 text-sm font-semibold text-violet-800 hover:bg-violet-100"
                  >
                    View details
                  </button>
                </div>
                {item.investigation_status === 'completed' && item.conclusion && (
                  <p className="mt-2 rounded-xl border border-emerald-200 bg-emerald-50 p-3 text-sm text-emerald-900">
                    <strong>Authority conclusion:</strong> {item.conclusion}
                  </p>
                )}
              </article>
            ))}
          </div>
        )}
      </section>

      {selectedRequestId && token && userId && (
        <EvidenceRequestModal
          requestId={selectedRequestId}
          token={token}
          userId={userId}
          onClose={closeRequest}
          onSubmitted={() => setRefreshKey((value) => value + 1)}
        />
      )}

      {selectedInvestigationId && token && (
        <InvestigationDetailModal
          investigationId={selectedInvestigationId}
          token={token}
          onClose={closeInvestigation}
          onOpenRequest={openRequestFromInvestigation}
        />
      )}
    </div>
  )
}
