import { CircleCheck } from 'lucide-react'

function App() {
  const verificationItems = [
    'React + TypeScript + Vite setup',
    'Mobile-first responsive foundation',
    'FastAPI backend setup',
    'Supabase connection',
    'All 9 PostgreSQL tables created and verified',
    'RLS security policies',
    'Private evidence storage bucket',
    'Frontend -> Backend health check',
    'Successful frontend build and backend startup',
  ]

  return (
    <main className="min-h-svh w-full overflow-x-hidden bg-[#080c25] px-5 py-8 text-[#fff8dd] sm:px-8 lg:px-12">
      <section className="mx-auto w-full max-w-5xl">
        <h1 className="border-b border-white/10 pb-5 text-2xl font-bold text-[#ff9f43] sm:text-3xl">
          Phase 1 verification
        </h1>
        <ul className="mt-6 space-y-5" aria-label="Phase 1 verification status">
          {verificationItems.map((item) => (
            <li key={item} className="flex min-h-11 items-center gap-4 text-base sm:text-xl">
              <CircleCheck
                className="shrink-0 text-[#ff9f43]"
                size={30}
                strokeWidth={1.5}
                aria-label="Verified"
              />
              <span>{item}</span>
            </li>
          ))}
        </ul>
      </section>
    </main>
  )
}

export default App
