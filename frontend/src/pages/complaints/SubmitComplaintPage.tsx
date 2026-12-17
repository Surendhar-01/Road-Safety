import { useEffect, useRef, useState } from 'react'
import { Camera, Crosshair, ImagePlus, Trash2 } from 'lucide-react'
import { LocationMap } from '../../components/LocationMap'
import { ErrorState } from '../../components/ErrorState'
import { getErrorMessage } from '../../services/api'
import { supabase } from '../../services/supabase'
import { useAuth } from '../../hooks/useAuth'
import { addEvidence, createComplaint } from '../../services/complaints'
import { useNavigate } from 'react-router-dom'

const CATEGORIES = [
  'Potholes and damaged roads',
  'Poor street lighting',
  'Missing or damaged road signs',
  'Faded road markings',
  'Unsafe pedestrian crossings',
  'Blocked footpaths',
  'Poor road visibility',
  'Waterlogging and drainage issues',
  'Dangerous road conditions',
  'Other',
]

interface PhotoFile {
  file: File
  preview: string
}

export function SubmitComplaintPage() {
  const { session } = useAuth()
  const navigate = useNavigate()
  const fileInput = useRef<HTMLInputElement>(null)
  const [submitting, setSubmitting] = useState(false)
  const [error, setError] = useState('')
  const [success, setSuccess] = useState('')
  const [progress, setProgress] = useState(0)
  const [locationLoading, setLocationLoading] = useState(false)
  const [latitude, setLatitude] = useState<number | null>(null)
  const [longitude, setLongitude] = useState<number | null>(null)
  const [photos, setPhotos] = useState<PhotoFile[]>([])
  const [form, setForm] = useState({
    title: '',
    description: '',
    category: '',
    severity: '',
    observedAt: '',
    roadName: '',
    address: '',
  })

  const photosRef = useRef<PhotoFile[]>([])
  useEffect(() => {
    photosRef.current = photos
  }, [photos])
  useEffect(
    () => () => {
      photosRef.current.forEach((photo) => URL.revokeObjectURL(photo.preview))
    },
    [],
  )

  const update = (field: keyof typeof form, value: string) =>
    setForm((current) => ({ ...current, [field]: value }))

  const getLocation = () => {
    if (!navigator.geolocation) {
      setError('Geolocation is not supported by this browser. Enter the location manually.')
      return
    }
    setLocationLoading(true)
    setError('')
    navigator.geolocation.getCurrentPosition(
      (position) => {
        setLatitude(position.coords.latitude)
        setLongitude(position.coords.longitude)
        setLocationLoading(false)
      },
      (locationError) => {
        setLocationLoading(false)
        setError(
          locationError.code === locationError.PERMISSION_DENIED
            ? 'Location permission was denied. Select the location manually on the map.'
            : 'Could not determine your location. Select it manually.',
        )
      },
      { enableHighAccuracy: true, timeout: 15000, maximumAge: 30000 },
    )
  }

  const selectPhotos = (files: FileList | null) => {
    if (!files) return
    setError('')
    const selected: PhotoFile[] = []
    for (const file of Array.from(files)) {
      if (!['image/jpeg', 'image/png', 'image/webp'].includes(file.type)) {
        setError('Only JPG, PNG, and WEBP images are supported.')
        continue
      }
      if (file.size > 10 * 1024 * 1024) {
        setError('Each photograph must be 10 MB or smaller.')
        continue
      }
      if (photos.length + selected.length >= 5) break
      selected.push({ file, preview: URL.createObjectURL(file) })
    }
    setPhotos((current) => [...current, ...selected].slice(0, 5))
    // Reset the input so the same file can be selected again after removal.
    if (fileInput.current) fileInput.current.value = ''
  }

  const removePhoto = (index: number) => {
    setPhotos((current) => {
      URL.revokeObjectURL(current[index].preview)
      return current.filter((_, photoIndex) => photoIndex !== index)
    })
  }

  const submit = async (event: React.FormEvent) => {
    event.preventDefault()
    setError('')
    setSuccess('')
    if (!session || !supabase) {
      setError('A valid authenticated citizen session is required.')
      return
    }
    const title = form.title.trim()
    const description = form.description.trim()
    if (title.length < 3 || title.length > 200) {
      setError('Enter a complaint title between 3 and 200 characters.')
      return
    }
    if (description.length < 10 || description.length > 5000) {
      setError('Enter a detailed description between 10 and 5000 characters.')
      return
    }
    if (form.roadName.trim().length > 300 || form.address.trim().length > 500) {
      setError('Road name must be 300 characters or fewer and address 500 characters or fewer.')
      return
    }
    if (!form.category || !form.severity || !form.observedAt) {
      setError('Category, severity, and observation date/time are required.')
      return
    }
    const observedDate = new Date(form.observedAt)
    if (Number.isNaN(observedDate.getTime())) {
      setError('Enter a valid observation date and time.')
      return
    }
    if (observedDate.getTime() > Date.now() + 60_000) {
      setError('Observation date and time cannot be in the future.')
      return
    }
    if (latitude === null || longitude === null) {
      setError('Capture or select a GPS location before submission.')
      return
    }
    if (submitting) return

    setSubmitting(true)
    setProgress(0)
    let complaintId: string | null = null
    const uploadedPaths: string[] = []

    try {
      const complaint = await createComplaint(session.access_token, {
        title,
        description,
        category: form.category,
        severity: form.severity,
        observation_type: 'public_complaint',
        latitude,
        longitude,
        address: form.address.trim() || undefined,
        road_name: form.roadName.trim() || undefined,
        observed_at: observedDate.toISOString(),
      })
      complaintId = complaint.id

      for (let index = 0; index < photos.length; index += 1) {
        const photo = photos[index]
        const extension =
          photo.file.type === 'image/jpeg'
            ? 'jpg'
            : photo.file.type === 'image/webp'
              ? 'webp'
              : 'png'
        const storagePath =
          `${session.user.id}/${complaint.id}/${crypto.randomUUID()}.${extension}`
        const { error: uploadError } = await supabase.storage
          .from('roadsage-evidence')
          .upload(storagePath, photo.file, {
            cacheControl: '3600',
            upsert: false,
            contentType: photo.file.type,
          })
        if (uploadError) throw new Error(`Evidence upload failed: ${uploadError.message}`)
        uploadedPaths.push(storagePath)
        await addEvidence(session.access_token, complaint.id, {
          file_type: extension,
          storage_path: storagePath,
          captured_at: new Date().toISOString(),
          latitude,
          longitude,
        })
        setProgress(Math.round(((index + 1) / photos.length) * 100))
      }

      setSuccess('Complaint submitted successfully.')
      setTimeout(() => navigate(`/citizen/reports/${complaint.id}`), 900)
    } catch (submissionError) {
      if (supabase && complaintId && uploadedPaths.length > 0) {
        await supabase.storage.from('roadsage-evidence').remove(uploadedPaths)
      }
      if (supabase && complaintId) {
        await supabase
          .from('complaints')
          .delete()
          .eq('id', complaintId)
          .eq('user_id', session.user.id)
      }
      setError(getErrorMessage(submissionError, 'Complaint submission failed.'))
    } finally {
      setSubmitting(false)
    }
  }

  return (
    <form onSubmit={submit} className="mx-auto max-w-5xl space-y-6">
      <div>
        <p className="text-sm text-slate-500">Citizen report</p>
        <h1 className="mt-1 text-2xl font-bold text-slate-950">Submit a road complaint</h1>
      </div>
      {error && <ErrorState message={error} />}
      {success && <div className="rounded-xl border border-emerald-200 bg-emerald-50 p-4 text-sm text-emerald-700" role="status">{success}</div>}

      <div className="grid gap-5 lg:grid-cols-2">
        <section className="space-y-5 rounded-2xl border border-slate-200 bg-white p-5">
          <h2 className="font-bold text-slate-900">Complaint details</h2>
          <div>
            <label className="mb-2 block text-sm font-semibold" htmlFor="title">Complaint title</label>
            <input id="title" maxLength={200} className="min-h-12 w-full rounded-xl border border-slate-300 px-4" value={form.title} onChange={(event) => update('title', event.target.value)} />
          </div>
          <div>
            <label className="mb-2 block text-sm font-semibold" htmlFor="description">Detailed description</label>
            <textarea id="description" rows={5} maxLength={5000} className="w-full rounded-xl border border-slate-300 px-4 py-3" value={form.description} onChange={(event) => update('description', event.target.value)} />
          </div>
          <div className="grid gap-4 sm:grid-cols-2">
            <div>
              <label className="mb-2 block text-sm font-semibold" htmlFor="category">Road issue category</label>
              <select id="category" className="min-h-12 w-full rounded-xl border border-slate-300 px-3" value={form.category} onChange={(event) => update('category', event.target.value)}>
                <option value="">Select category</option>
                {CATEGORIES.map((category) => <option key={category} value={category}>{category}</option>)}
              </select>
            </div>
            <div>
              <label className="mb-2 block text-sm font-semibold" htmlFor="severity">Severity</label>
              <select id="severity" className="min-h-12 w-full rounded-xl border border-slate-300 px-3" value={form.severity} onChange={(event) => update('severity', event.target.value)}>
                <option value="">Select severity</option>
                <option value="low">Low</option>
                <option value="medium">Medium</option>
                <option value="high">High</option>
                <option value="critical">Critical</option>
              </select>
            </div>
          </div>
          <div>
            <label className="mb-2 block text-sm font-semibold" htmlFor="observedAt">Observation date and time</label>
            <input id="observedAt" type="datetime-local" className="min-h-12 w-full rounded-xl border border-slate-300 px-4" value={form.observedAt} onChange={(event) => update('observedAt', event.target.value)} />
          </div>
        </section>

        <section className="space-y-5 rounded-2xl border border-slate-200 bg-white p-5">
          <h2 className="font-bold text-slate-900">Location</h2>
          <div className="grid gap-4 sm:grid-cols-2">
            <div>
              <label className="mb-2 block text-sm font-semibold" htmlFor="roadName">Road name (optional)</label>
              <input id="roadName" maxLength={300} className="min-h-12 w-full rounded-xl border border-slate-300 px-4" value={form.roadName} onChange={(event) => update('roadName', event.target.value)} />
            </div>
            <div>
              <label className="mb-2 block text-sm font-semibold" htmlFor="address">Address (optional)</label>
              <input id="address" maxLength={500} className="min-h-12 w-full rounded-xl border border-slate-300 px-4" value={form.address} onChange={(event) => update('address', event.target.value)} />
            </div>
          </div>
          <button type="button" disabled={locationLoading} onClick={getLocation} className="flex min-h-12 w-full items-center justify-center gap-2 rounded-xl border border-blue-600 px-4 font-semibold text-blue-700">
            <Crosshair size={18} /> {locationLoading ? 'Getting location...' : 'Use current location'}
          </button>
          <div className="grid grid-cols-2 gap-3">
            <input aria-label="Latitude" type="number" step="any" placeholder="Latitude" className="min-h-12 w-full rounded-xl border border-slate-300 px-3" value={latitude ?? ''} onChange={(event) => setLatitude(event.target.value ? Number(event.target.value) : null)} />
            <input aria-label="Longitude" type="number" step="any" placeholder="Longitude" className="min-h-12 w-full rounded-xl border border-slate-300 px-3" value={longitude ?? ''} onChange={(event) => setLongitude(event.target.value ? Number(event.target.value) : null)} />
          </div>
          {latitude !== null && longitude !== null ? (
            <LocationMap latitude={latitude} longitude={longitude} selectable onSelect={(lat, lng) => { setLatitude(lat); setLongitude(lng) }} />
          ) : (
            <div className="grid min-h-48 place-items-center rounded-2xl border border-dashed border-slate-300 bg-slate-50 text-center text-sm text-slate-500">
              Select the current location or enter coordinates manually.
            </div>
          )}
        </section>
      </div>

      <section className="rounded-2xl border border-slate-200 bg-white p-5">
        <div className="flex items-center justify-between">
          <div><h2 className="font-bold text-slate-900">Supporting photographs</h2><p className="mt-1 text-xs text-slate-500">Up to 5 JPG, PNG or WEBP images, 10 MB each.</p></div>
          <button type="button" onClick={() => fileInput.current?.click()} className="flex min-h-11 items-center gap-2 rounded-xl bg-blue-50 px-4 text-sm font-semibold text-blue-700"><ImagePlus size={18} /> Add</button>
        </div>
        <input ref={fileInput} type="file" accept="image/jpeg,image/png,image/webp" capture="environment" multiple className="hidden" onChange={(event) => selectPhotos(event.target.files)} />
        {photos.length > 0 && (
          <div className="mt-4 grid grid-cols-2 gap-3 sm:grid-cols-3 lg:grid-cols-5">
            {photos.map((photo, index) => (
              <div key={photo.preview} className="relative overflow-hidden rounded-xl border border-slate-200">
                <img src={photo.preview} alt={`Evidence preview ${index + 1}`} className="h-32 w-full object-cover" />
                <button type="button" aria-label="Remove photograph" onClick={() => removePhoto(index)} className="absolute right-2 top-2 flex size-9 items-center justify-center rounded-full bg-white text-red-600 shadow"><Trash2 size={16} /></button>
              </div>
            ))}
          </div>
        )}
        {submitting && photos.length > 0 && <div className="mt-4 h-2 overflow-hidden rounded-full bg-slate-100"><div className="h-full bg-blue-600 transition-all" style={{ width: `${progress}%` }} /></div>}
      </section>

      <button type="submit" disabled={submitting} className="flex min-h-12 w-full items-center justify-center gap-2 rounded-xl bg-blue-600 px-6 font-semibold text-white disabled:opacity-60 sm:w-auto">
        <Camera size={18} /> {submitting ? 'Submitting...' : 'Submit complaint'}
      </button>
    </form>
  )
}
