import { useEffect, useState } from 'react'
import { useParams } from 'react-router-dom'
import { useAuth } from '../../hooks/useAuth'
import { getErrorMessage } from '../../services/api'
import { getComplaint, getEvidence } from '../../services/complaints'
import type { Complaint, ComplaintEvidence } from '../../types/complaints'
import { supabase } from '../../services/supabase'
import { Loading } from '../../components/Loading'
import { ErrorState } from '../../components/ErrorState'
import { LocationMap } from '../../components/LocationMap'
import { ComplaintAiPanel } from '../../components/ai/ComplaintAiPanel'

type ViewerRole = 'citizen' | 'authority' | 'admin'

const viewerLabels: Record<ViewerRole, string> = {
  citizen: 'My complaint',
  authority: 'Authority complaint detail',
  admin: 'Admin complaint detail',
}

interface DetailState {
  key: string
  complaint: Complaint
  evidence: ComplaintEvidence[]
  urls: Record<string, string>
}

export function ComplaintDetailPage({ role = 'citizen' }: { role?: ViewerRole }) {
  const { complaintId } = useParams()
  const { session } = useAuth()
  const [detail, setDetail] = useState<DetailState | null>(null)
  const [error, setError] = useState<{ key: string; message: string } | null>(null)
  const currentKey = complaintId ?? ''

  useEffect(() => {
    if (!session || !complaintId) return
    const key = complaintId
    let cancelled = false
    void Promise.all([
      getComplaint(session.access_token, complaintId),
      getEvidence(session.access_token, complaintId),
    ])
      .then(async ([complaintData, evidenceData]) => {
        if (cancelled) return
        const signedUrls: Record<string, string> = {}
        if (supabase) {
          for (const item of evidenceData) {
            if (cancelled) return
            const { data } = await supabase.storage
              .from('roadsage-evidence')
              .createSignedUrl(item.storage_path, 3600)
            if (data?.signedUrl) signedUrls[item.id] = data.signedUrl
          }
        }
        if (!cancelled) {
          setDetail({ key, complaint: complaintData, evidence: evidenceData, urls: signedUrls })
          setError(null)
        }
      })
      .catch((requestError: unknown) => {
        if (cancelled) return
        setError({ key, message: getErrorMessage(requestError, 'Could not load complaint details.') })
      })
    return () => {
      cancelled = true
    }
  }, [session, complaintId])

  const currentError = error?.key === currentKey ? error : null
  const currentDetail = detail?.key === currentKey ? detail : null

  if (currentError) return <ErrorState message={currentError.message} />
  if (!currentDetail) return <Loading label="Loading complaint..." />

  const { complaint, evidence, urls } = currentDetail

  return (
    <div className="space-y-5">
      <div><p className="text-sm text-slate-500">{viewerLabels[role]}</p><h1 className="mt-1 text-2xl font-bold text-slate-950">{complaint.title}</h1></div>
      <div className="grid gap-5 lg:grid-cols-[minmax(0,1fr)_340px]">
        <div className="space-y-5">
          <section className="rounded-2xl border border-slate-200 bg-white p-5">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <h2 className="font-bold text-slate-900">Description</h2>
              <span className="inline-flex items-center rounded-full border border-slate-200 bg-slate-50 px-2.5 py-1 text-xs font-medium text-slate-600">
                Citizen-submitted information · original kept unchanged
              </span>
            </div>
            <p className="mt-3 whitespace-pre-wrap text-sm leading-6 text-slate-600">{complaint.description}</p>
          </section>
          <section className="rounded-2xl border border-slate-200 bg-white p-5">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <h2 className="font-bold text-slate-900">Evidence photographs</h2>
              <span className="inline-flex items-center rounded-full border border-slate-200 bg-slate-50 px-2.5 py-1 text-xs font-medium text-slate-600">
                Citizen-submitted information · original images kept unchanged
              </span>
            </div>
            {evidence.length === 0 ? <p className="mt-3 text-sm text-slate-500">No evidence photographs are attached. AI text analysis still runs without photographs.</p> : <div className="mt-4 grid grid-cols-2 gap-3 sm:grid-cols-3">{evidence.map((item) => urls[item.id] ? <a key={item.id} href={urls[item.id]} target="_blank" rel="noreferrer"><img src={urls[item.id]} alt="Complaint evidence" className="h-40 w-full rounded-xl object-cover" /></a> : null)}</div>}
          </section>
          {complaint.latitude != null && complaint.longitude != null && <LocationMap latitude={complaint.latitude} longitude={complaint.longitude} />}
          {session && <ComplaintAiPanel key={complaint.id} token={session.access_token} complaintId={complaint.id} role={role} />}
        </div>
        <aside className="h-fit rounded-2xl border border-slate-200 bg-white p-5">
          <dl className="space-y-4 text-sm"><div><dt className="text-slate-500">Status</dt><dd className="mt-1 font-semibold capitalize text-slate-900">{complaint.status.replaceAll('_', ' ')}</dd></div><div><dt className="text-slate-500">Category</dt><dd className="mt-1 font-semibold text-slate-900">{complaint.category}</dd></div><div><dt className="text-slate-500">Severity</dt><dd className="mt-1 font-semibold capitalize text-slate-900">{complaint.severity}</dd></div><div><dt className="text-slate-500">Submitted</dt><dd className="mt-1 font-semibold text-slate-900">{new Date(complaint.created_at).toLocaleString()}</dd></div><div><dt className="text-slate-500">Address</dt><dd className="mt-1 font-semibold text-slate-900">{complaint.address || 'Not provided'}</dd></div><div><dt className="text-slate-500">Road name</dt><dd className="mt-1 font-semibold text-slate-900">{complaint.road_name || 'Not provided'}</dd></div></dl>
        </aside>
      </div>
    </div>
  )
}
