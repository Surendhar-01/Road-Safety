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
  const cameraVideo = useRef<HTMLVideoElement>(null)
  const cameraStream = useRef<MediaStream | null>(null)
  const [cameraOpen, setCameraOpen] = useState(false)
  const [cameraStarting, setCameraStarting] = useState(false)
  const [submitting, setSubmitting] = useState(false)
  const [error, setError] = useState('')
  const [success, setSuccess] = useState('')
  const [progress, setProgress] = useState(0)
  const [locationLoading, setLocationLoading] = useState(false)
  const [latitude, setLatitude] = useState<number | null>(null)
  const [longitude, setLongitude] = useState<number | null>(null)
  const [locationAccuracy, setLocationAccuracy] = useState<number | null>(null)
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
      cameraStream.current?.getTracks().forEach((track) => track.stop())
    },
    [],
  )

  const update = (field: keyof typeof form, value: string) =>
    setForm((current) => ({ ...current, [field]: value }))

  const getLocation = () => {
    if (!window.isSecureContext) {
      setError(
        'Live location detection requires HTTPS or localhost. Open this page over a secure connection or enter the coordinates manually.',
      )
      return
    }
    if (!navigator.geolocation) {
      setError('Geolocation is not supported by this browser. Enter the location manually.')
      return
    }
    setLocationLoading(true)
    setLocationAccuracy(null)
    setError('')
    let settled = false

    const applyPosition = (position: GeolocationPosition) => {
      if (settled) return
      const lat = position.coords.latitude
      const lng = position.coords.longitude
      if (
        !Number.isFinite(lat) ||
        !Number.isFinite(lng) ||
        lat < -90 ||
        lat > 90 ||
        lng < -180 ||
        lng > 180
      ) {
        setLocationLoading(false)
        setError('The browser returned invalid coordinates. Please retry or select the location on the map.')
        settled = true
        return
      }
      settled = true
      setLatitude(lat)
      setLongitude(lng)
      setLocationAccuracy(
        Number.isFinite(position.coords.accuracy)
          ? Math.max(0, position.coords.accuracy)
          : null,
      )
      setLocationLoading(false)
      setError('')
    }

    const locationErrorMessage = (locationError: GeolocationPositionError) =>
      locationError.code === locationError.PERMISSION_DENIED
        ? 'Location permission was denied. Allow location access for this site in browser settings, then press “Use current location” again.'
        : locationError.code === locationError.POSITION_UNAVAILABLE
          ? 'Location is unavailable. Enable device GPS/location services and turn on Wi-Fi, or select the location manually.'
          : 'Location detection timed out. Move near a window or outdoors and try again.'

    navigator.geolocation.getCurrentPosition(
      applyPosition,
      (firstError) => {
        if (settled) return
        if (firstError.code === firstError.PERMISSION_DENIED) {
          settled = true
          setLocationLoading(false)
          setError(locationErrorMessage(firstError))
          return
        }

        // Retry once using a faster network/GPS-assisted location if the
        // high-accuracy request times out or cannot obtain a satellite fix.
        navigator.geolocation.getCurrentPosition(
          applyPosition,
          (fallbackError) => {
            if (settled) return
            settled = true
            setLocationLoading(false)
            setError(locationErrorMessage(fallbackError))
          },
          { enableHighAccuracy: false, timeout: 20000, maximumAge: 5000 },
        )
      },
      { enableHighAccuracy: true, timeout: 12000, maximumAge: 0 },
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

  const openCamera = async () => {
    setError('')
    if (photos.length >= 5) {
      setError('You can add up to 5 supporting photographs.')
      return
    }
    if (!navigator.mediaDevices?.getUserMedia) {
      setError('Direct camera access is not supported by this browser.')
      return
    }
    setCameraStarting(true)
    setCameraOpen(true)
    try {
      const stream = await navigator.mediaDevices.getUserMedia({
        video: {
          facingMode: { ideal: 'environment' },
          width: { ideal: 1280 },
          height: { ideal: 720 },
        },
        audio: false,
      })
      cameraStream.current = stream
      if (cameraVideo.current) {
        cameraVideo.current.srcObject = stream
        await cameraVideo.current.play()
      }
    } catch (cameraError) {
      setCameraOpen(false)
      const denied =
        cameraError instanceof DOMException &&
        (cameraError.name === 'NotAllowedError' || cameraError.name === 'SecurityError')
      setError(
        denied
          ? 'Camera permission was denied. Allow camera access in your browser and try again.'
          : 'Could not access the camera. Check that it is available and not being used by another app.',
      )
    } finally {
      setCameraStarting(false)
    }
  }

  const closeCamera = () => {
    cameraStream.current?.getTracks().forEach((track) => track.stop())
    cameraStream.current = null
    if (cameraVideo.current) cameraVideo.current.srcObject = null
    setCameraOpen(false)
  }

  const capturePhoto = () => {
    const video = cameraVideo.current
    if (!video || !video.videoWidth || !video.videoHeight) {
      setError('The camera is still starting. Please try again.')
      return
    }
    if (photos.length >= 5) {
      setError('You can add up to 5 supporting photographs.')
      closeCamera()
      return
    }

    const canvas = document.createElement('canvas')
    canvas.width = video.videoWidth
    canvas.height = video.videoHeight
    const context = canvas.getContext('2d')
    if (!context) {
      setError('Could not capture the photograph.')
      return
    }
    context.drawImage(video, 0, 0, canvas.width, canvas.height)
    canvas.toBlob(
      (blob) => {
        if (!blob) {
          setError('Could not capture the photograph.')
          return
        }
        if (blob.size > 10 * 1024 * 1024) {
          setError('Each photograph must be 10 MB or smaller.')
          return
        }
        const file = new File([blob], `road-safety-${Date.now()}.jpg`, {
          type: 'image/jpeg',
        })
        const preview = URL.createObjectURL(file)
        setPhotos((current) =>
          current.length < 5 ? [...current, { file, preview }] : current,
        )
      },
      'image/jpeg',
      0.92,
    )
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
    if (
      !Number.isFinite(latitude) ||
      !Number.isFinite(longitude) ||
      latitude < -90 ||
      latitude > 90 ||
      longitude < -180 ||
      longitude > 180
    ) {
      setError('Enter a valid latitude between -90 and 90 and longitude between -180 and 180.')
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
            <input aria-label="Latitude" type="number" min="-90" max="90" step="any" placeholder="Latitude" className="min-h-12 w-full rounded-xl border border-slate-300 px-3" value={latitude ?? ''} onChange={(event) => { setLatitude(event.target.value ? Number(event.target.value) : null); setLocationAccuracy(null) }} />
            <input aria-label="Longitude" type="number" min="-180" max="180" step="any" placeholder="Longitude" className="min-h-12 w-full rounded-xl border border-slate-300 px-3" value={longitude ?? ''} onChange={(event) => { setLongitude(event.target.value ? Number(event.target.value) : null); setLocationAccuracy(null) }} />
          </div>
          {latitude !== null && longitude !== null && locationAccuracy !== null && (
            <p className="text-xs text-slate-500">
              Live GPS accuracy: approximately {Math.round(locationAccuracy)} m
              {locationAccuracy > 100 ? ' — location may be approximate; verify the map marker.' : ''}
            </p>
          )}
          {latitude !== null && longitude !== null ? (
            <LocationMap latitude={latitude} longitude={longitude} selectable onSelect={(lat, lng) => { setLatitude(lat); setLongitude(lng); setLocationAccuracy(null) }} />
          ) : (
            <div className="grid min-h-48 place-items-center rounded-2xl border border-dashed border-slate-300 bg-slate-50 text-center text-sm text-slate-500">
              Select the current location or enter coordinates manually.
            </div>
          )}
        </section>
      </div>

      <section className="rounded-2xl border border-slate-200 bg-white p-5">
        <div className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
          <div><h2 className="font-bold text-slate-900">Supporting photographs</h2><p className="mt-1 text-xs text-slate-500">Up to 5 JPG, PNG or WEBP images, 10 MB each.</p></div>
          <div className="flex gap-2">
            <button type="button" onClick={openCamera} className="flex min-h-11 flex-1 items-center justify-center gap-2 rounded-xl border border-blue-600 px-4 text-sm font-semibold text-blue-700 sm:flex-none"><Camera size={18} /> Camera</button>
            <button type="button" onClick={() => fileInput.current?.click()} className="flex min-h-11 flex-1 items-center justify-center gap-2 rounded-xl bg-blue-50 px-4 text-sm font-semibold text-blue-700 sm:flex-none"><ImagePlus size={18} /> Add</button>
          </div>
        </div>
        <input ref={fileInput} type="file" accept="image/jpeg,image/png,image/webp" multiple className="hidden" onChange={(event) => selectPhotos(event.target.files)} />
        {cameraOpen && (
          <div className="fixed inset-0 z-50 flex items-center justify-center bg-slate-950/80 p-4" role="dialog" aria-modal="true" aria-label="Take a photograph">
            <div className="w-full max-w-lg overflow-hidden rounded-2xl bg-slate-950 shadow-2xl">
              <video
                ref={cameraVideo}
                autoPlay
                playsInline
                muted
                className="aspect-[3/4] w-full bg-black object-contain sm:aspect-video"
              />
              <div className="flex gap-3 p-4">
                <button type="button" onClick={closeCamera} className="min-h-12 flex-1 rounded-xl border border-slate-600 px-4 font-semibold text-white">Cancel</button>
                <button type="button" onClick={capturePhoto} disabled={cameraStarting} className="flex min-h-12 flex-1 items-center justify-center gap-2 rounded-xl bg-blue-600 px-4 font-semibold text-white disabled:opacity-60"><Camera size={18} /> Capture photo</button>
              </div>
            </div>
          </div>
        )}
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
